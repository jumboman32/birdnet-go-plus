import type { InferenceModel } from './inference.types';

/** Live camera readings returned by the authenticated Frigate camera endpoint. */
export interface StationCameras {
  enabled: boolean;
  cameras: { name: string; online: boolean; fps: number }[];
}

/** Safe import-worker diagnostics; counters reset when the server restarts. */
export interface StationImports {
  enabled: boolean;
  connected: boolean;
  lastSuccessfulImport: string | null;
  totalImported: number;
  polls: number;
  failures: number;
}

/** A model's current processing verdict, including unknown and scheduled pauses. */
export type StationModelState = 'healthy' | 'warning' | 'critical' | 'unknown' | 'paused';

const MIN_STALE_SECONDS = 60;
const STALE_CLIP_MULTIPLIER = 4;

/** Diagnose audio activity from successful analysis windows, never from bird detections. */
export function stationModelState(
  model: InferenceModel,
  snapshotAtUnix: number
): StationModelState {
  if (model.paused) return 'paused';
  if (model.health?.state === 'failing') return 'critical';
  if (model.sources.length === 0 || model.sources.some(source => source.notRunning))
    return 'warning';
  const lastSuccess = model.health?.lastSuccessAtUnix;
  if (!lastSuccess || !Number.isFinite(lastSuccess)) return 'unknown';
  const staleSeconds = Math.max(
    MIN_STALE_SECONDS,
    model.spec.clipLengthSec * STALE_CLIP_MULTIPLIER
  );
  if (snapshotAtUnix - lastSuccess > staleSeconds) return 'warning';
  return model.health?.state === 'ok' ? 'healthy' : 'unknown';
}
