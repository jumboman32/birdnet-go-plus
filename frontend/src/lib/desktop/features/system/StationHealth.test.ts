import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, screen } from '@testing-library/svelte';
import { renderTyped } from '../../../../test/render-helpers';
import { api } from '$lib/utils/api';
import StationHealth from './StationHealth.svelte';
import { stationModelState, type StationCameras, type StationImports } from './stationHealth';
import type { InferenceModel, InferenceStatusResponse } from './inference.types';

const SNAPSHOT_TIME = 1_800_000_000;

function model(overrides: Partial<InferenceModel> = {}): InferenceModel {
  return {
    id: 'birdnet',
    name: 'BirdNET',
    backend: 'TFLite',
    isStock: true,
    spec: { sampleRate: 48000, clipLengthSec: 3 },
    numSpecies: 6522,
    stats: { invocations: 10, avgMs: 38, maxMs: 50 },
    memory: { approximate: true },
    sources: [{ id: 'mic', name: 'Microphone' }],
    metricKeys: { avgMs: 'avg', rtf: 'rtf', throughput: 'throughput', errorRate: 'errors' },
    health: {
      state: 'ok',
      consecutiveFailures: 0,
      failureThreshold: 3,
      inferenceCount: 10,
      lastSuccessAtUnix: SNAPSHOT_TIME - 1,
    },
    ...overrides,
  };
}

function snapshot(models: InferenceModel[] = [model()]): InferenceStatusResponse {
  return {
    hardware: { arch: 'amd64', cpuModel: 'CPU', environment: 'Docker', fp16: true },
    backends: {
      tflite: { available: true },
      onnx: { available: false },
      openvino: { supported: false, active: false },
    },
    models,
    snapshotAtUnix: SNAPSHOT_TIME,
    defaultTargets: ['birdnet'],
    acousticModelsState: 'ok',
    audio: {
      queueDepth: 0,
      queueCapacity: 8,
      droppedChunksTotal: 2,
      metricKeys: { queueDepth: 'queue' },
    },
  };
}

const cameras: StationCameras = {
  enabled: true,
  cameras: [{ name: 'Feeder', online: true, fps: 5 }],
};
const imports: StationImports = {
  enabled: true,
  connected: true,
  lastSuccessfulImport: null,
  totalImported: 42,
  polls: 10,
  failures: 0,
};

function serveStatus(inference = snapshot()) {
  return vi.spyOn(api, 'get').mockImplementation(async url => {
    if (url.endsWith('/cameras')) return cameras;
    if (url.endsWith('/status')) return imports;
    return inference;
  });
}

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.useRealTimers();
});

describe('Station audio health', () => {
  it('uses successful analysis windows even when no birds are detected', () => {
    expect(stationModelState(model(), SNAPSHOT_TIME)).toBe('healthy');
  });
  it('reports stalled processing and disconnected sources as warnings', () => {
    expect(stationModelState(model(), SNAPSHOT_TIME + 120)).toBe('warning');
    expect(
      stationModelState(
        model({ sources: [{ id: 'mic', name: 'Microphone', notRunning: true }] }),
        SNAPSHOT_TIME
      )
    ).toBe('warning');
  });
  it('distinguishes failures, scheduled pauses and missing measurements', () => {
    const failing = model({
      health: { state: 'failing', consecutiveFailures: 3, failureThreshold: 3, inferenceCount: 3 },
    });
    expect(stationModelState(failing, SNAPSHOT_TIME)).toBe('critical');
    expect(stationModelState({ ...failing, paused: true }, SNAPSHOT_TIME)).toBe('paused');
    expect(stationModelState(model({ health: undefined }), SNAPSHOT_TIME)).toBe('unknown');
  });
});

describe('Station Health', () => {
  it('shows real camera, import and audio measurements', async () => {
    serveStatus();
    renderTyped(StationHealth);
    expect(await screen.findByText('Feeder')).toBeInTheDocument();
    expect(screen.getByText('1 / 1')).toBeInTheDocument();
    expect(screen.getByText('38.0 ms')).toBeInTheDocument();
    expect(screen.getByText('42')).toBeInTheDocument();
    expect(screen.getByText('2')).toBeInTheDocument();
    expect(screen.getByText('system.stationHealth.liveNote')).toBeInTheDocument();
  });

  it('keeps working readings visible and clears stale readings after a failed refresh', async () => {
    const get = serveStatus();
    renderTyped(StationHealth);
    await screen.findByText('Feeder');
    get.mockImplementation(async url => {
      if (url.endsWith('/cameras')) throw new Error('Unavailable');
      if (url.endsWith('/status')) return imports;
      return snapshot();
    });
    await fireEvent.click(screen.getByRole('button', { name: 'common.refresh' }));
    expect(await screen.findByText('system.stationHealth.partialError')).toBeInTheDocument();
    expect(screen.queryByText('Feeder')).not.toBeInTheDocument();
    expect(screen.queryByText('1 / 1')).not.toBeInTheDocument();
    expect(screen.getByText('38.0 ms')).toBeInTheDocument();
  });

  it('shows configuration guidance when cameras are disabled', async () => {
    vi.spyOn(api, 'get').mockImplementation(async url => {
      if (url.endsWith('/cameras')) return { enabled: false, cameras: [] } satisfies StationCameras;
      if (url.endsWith('/status')) return { ...imports, enabled: false, connected: false };
      return snapshot([]);
    });
    renderTyped(StationHealth);
    expect(await screen.findByText('cameraLive.disabled')).toBeInTheDocument();
    expect(screen.getByText('system.stationHealth.notConfigured')).toBeInTheDocument();
    expect(screen.queryByText('health.status.healthy')).not.toBeInTheDocument();
  });

  it('Accessibility: labels loading and refresh and lets failed requests be retried', async () => {
    const get = vi.spyOn(api, 'get').mockRejectedValue(new Error('Unavailable'));
    renderTyped(StationHealth);
    expect(screen.getByRole('button', { name: 'common.loading' })).toHaveAttribute(
      'aria-disabled',
      'true'
    );
    expect(await screen.findByText('system.stationHealth.partialError')).toBeInTheDocument();
    get.mockImplementation(async url =>
      url.endsWith('/cameras') ? cameras : url.endsWith('/status') ? imports : snapshot()
    );
    await fireEvent.click(screen.getByRole('button', { name: 'common.refresh' }));
    expect(await screen.findByText('Feeder')).toBeInTheDocument();
    expect(screen.queryByText('system.stationHealth.partialError')).not.toBeInTheDocument();
  });

  it('stops polling while hidden, resumes on return, and aborts on unmount', async () => {
    let hidden = false;
    vi.spyOn(document, 'hidden', 'get').mockImplementation(() => hidden);
    const get = serveStatus();
    const view = renderTyped(StationHealth);
    await screen.findByText('Feeder');
    vi.useFakeTimers();
    hidden = true;
    document.dispatchEvent(new Event('visibilitychange'));
    await vi.advanceTimersByTimeAsync(30_000);
    expect(get).toHaveBeenCalledTimes(3);
    hidden = false;
    document.dispatchEvent(new Event('visibilitychange'));
    await vi.advanceTimersByTimeAsync(0);
    expect(get).toHaveBeenCalledTimes(6);
    const signal = get.mock.calls.at(-1)?.[1]?.signal;
    view.unmount();
    expect(signal?.aborted).toBe(true);
    await vi.advanceTimersByTimeAsync(30_000);
    expect(get).toHaveBeenCalledTimes(6);
  });

  it('polls again after the previous requests finish', async () => {
    vi.useFakeTimers();
    const get = serveStatus();
    renderTyped(StationHealth);
    await vi.advanceTimersByTimeAsync(0);
    expect(get).toHaveBeenCalledTimes(3);
    await vi.advanceTimersByTimeAsync(15_000);
    expect(get).toHaveBeenCalledTimes(6);
  });
});
