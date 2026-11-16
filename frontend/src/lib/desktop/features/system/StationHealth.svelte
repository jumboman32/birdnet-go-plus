<script lang="ts">
  import { onMount } from 'svelte';
  import { Activity, Camera, Mic, RefreshCw, ArrowDownToLine } from '@lucide/svelte';
  import Card from '$lib/desktop/components/ui/Card.svelte';
  import StatusPill from '$lib/desktop/components/ui/StatusPill.svelte';
  import ErrorAlert from '$lib/desktop/components/ui/ErrorAlert.svelte';
  import { api } from '$lib/utils/api';
  import { t } from '$lib/i18n';
  import { formatDateTime, formatNumber } from '$lib/utils/formatters';
  import { buildAppUrl } from '$lib/utils/urlHelpers';
  import type { InferenceStatusResponse } from './inference.types';
  import { stationModelState, type StationCameras, type StationImports } from './stationHealth';

  const REFRESH_INTERVAL_MS = 15_000;
  const MILLISECONDS_PER_SECOND = 1000;
  let cameras = $state<StationCameras | null>(null);
  let imports = $state<StationImports | null>(null);
  let inference = $state<InferenceStatusResponse | null>(null);
  let loading = $state(true);
  let failed = $state(false);
  let updatedAt = $state<Date | null>(null);
  let refresh: () => void = () => {};

  const onlineCameras = $derived(cameras?.cameras.filter(camera => camera.online).length ?? 0);
  const measuredModels = $derived(
    inference?.models.filter(
      model => model.stats.invocations > 0 && Number.isFinite(model.stats.avgMs)
    ) ?? []
  );
  const averageInference = $derived.by(() => {
    const invocations = measuredModels.reduce((sum, model) => sum + model.stats.invocations, 0);
    return invocations > 0
      ? measuredModels.reduce(
          (sum, model) => sum + model.stats.avgMs * model.stats.invocations,
          0
        ) / invocations
      : null;
  });
  const lastAudioSuccess = $derived.by(() => {
    const times =
      inference?.models
        .map(model => model.health?.lastSuccessAtUnix ?? 0)
        .filter(Number.isFinite) ?? [];
    const latest = Math.max(0, ...times);
    return latest > 0 ? new Date(latest * MILLISECONDS_PER_SECOND) : null;
  });
  const tiles = $derived([
    {
      id: 'cameras',
      label: t('system.stationHealth.camerasOnline'),
      icon: Camera,
      value:
        cameras?.enabled && cameras.cameras.length
          ? `${onlineCameras} / ${cameras.cameras.length}`
          : t('common.unknown'),
    },
    {
      id: 'inference',
      label: t('system.stationHealth.audioInference'),
      icon: Activity,
      value:
        averageInference === null ? t('common.unknown') : `${formatNumber(averageInference, 1)} ms`,
    },
    {
      id: 'audio',
      label: t('system.stationHealth.lastAudio'),
      icon: Mic,
      value: lastAudioSuccess ? formatDateTime(lastAudioSuccess) : t('common.unknown'),
    },
    {
      id: 'imports',
      label: t('system.stationHealth.imported'),
      icon: ArrowDownToLine,
      value: imports ? formatNumber(imports.totalImported) : t('common.unknown'),
    },
  ]);

  onMount(() => {
    let disposed = false;
    let generation = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let request: AbortController | undefined;

    async function load() {
      clearTimeout(timer);
      request?.abort();
      request = new AbortController();
      const current = ++generation;
      loading = true;
      const options = { signal: request.signal };
      const [cameraResult, importResult, inferenceResult] = await Promise.allSettled([
        api.get<StationCameras>('/api/v2/integrations/frigate/cameras', options),
        api.get<StationImports>('/api/v2/integrations/frigate/status', options),
        api.get<InferenceStatusResponse>('/api/v2/system/inference', options),
      ]);
      if (disposed || current !== generation) return;
      cameras = cameraResult.status === 'fulfilled' ? cameraResult.value : null;
      imports = importResult.status === 'fulfilled' ? importResult.value : null;
      inference = inferenceResult.status === 'fulfilled' ? inferenceResult.value : null;
      failed = [cameraResult, importResult, inferenceResult].some(
        result => result.status === 'rejected'
      );
      updatedAt = new Date();
      loading = false;
      if (!document.hidden) timer = setTimeout(load, REFRESH_INTERVAL_MS);
    }

    refresh = () => {
      if (!disposed && !document.hidden) void load();
    };
    function visibilityChanged() {
      generation++;
      request?.abort();
      clearTimeout(timer);
      loading = false;
      if (!document.hidden) refresh();
    }
    document.addEventListener('visibilitychange', visibilityChanged);
    if (!document.hidden) refresh();
    else loading = false;
    return () => {
      disposed = true;
      refresh = () => {};
      request?.abort();
      clearTimeout(timer);
      document.removeEventListener('visibilitychange', visibilityChanged);
    };
  });
</script>

<section class="space-y-5" aria-label={t('system.stationHealth.title')}>
  <div class="flex flex-wrap items-start justify-between gap-4">
    <div>
      <h1 class="flex items-center gap-2 text-2xl font-semibold">
        <Activity size={24} aria-hidden="true" />{t('system.stationHealth.title')}
      </h1>
      <p class="mt-1 text-sm text-[var(--color-base-content)]/70">
        {t('system.stationHealth.description')}
      </p>
    </div>
    <button
      type="button"
      class="inline-flex items-center gap-2 rounded-lg border border-[var(--border-200)] px-3 py-2 text-sm hover:bg-[var(--color-base-200)] focus-visible:outline-2 focus-visible:outline-offset-2 aria-disabled:opacity-60"
      aria-disabled={loading}
      onclick={() => {
        if (!loading) refresh();
      }}
    >
      <RefreshCw size={16} class={loading ? 'animate-spin' : ''} aria-hidden="true" />
      {loading ? t('common.loading') : t('common.refresh')}
    </button>
  </div>
  <p role="status" class="text-sm text-[var(--color-base-content)]/65">
    {loading
      ? t('common.loading')
      : updatedAt
        ? t('system.stationHealth.updated', { time: formatDateTime(updatedAt) })
        : t('common.ui.noData')}
  </p>
  {#if failed}<ErrorAlert message={t('system.stationHealth.partialError')} />{/if}

  <div class="grid grid-cols-2 gap-4 xl:grid-cols-4">
    {#each tiles as tile (tile.id)}
      <Card>
        <div class="flex items-center gap-2 text-sm text-[var(--color-base-content)]/65">
          <tile.icon size={16} aria-hidden="true" />{tile.label}
        </div>
        <p class="mt-3 text-xl font-semibold tabular-nums">
          {loading && !updatedAt ? t('common.loading') : tile.value}
        </p>
      </Card>
    {/each}
  </div>

  <Card title={t('system.stationHealth.pipeline')}>
    <ul class="divide-y divide-[var(--border-100)]">
      {#each cameras?.cameras ?? [] as camera (camera.name)}
        <li class="flex flex-wrap items-center justify-between gap-3 py-4">
          <div>
            <p class="font-semibold">{camera.name}</p>
            <p class="text-sm text-[var(--color-base-content)]/65">
              {formatNumber(camera.fps, 1)} FPS
            </p>
          </div>
          <StatusPill
            variant={camera.online ? 'success' : 'error'}
            label={camera.online ? t('cameraLive.live') : t('cameraLive.offline')}
          />
        </li>
      {:else}
        <li class="py-4 text-sm text-[var(--color-base-content)]/65">
          {!cameras
            ? t('common.unknown')
            : cameras.enabled
              ? t('cameraLive.empty')
              : t('cameraLive.disabled')}
        </li>
      {/each}
      <li class="flex flex-wrap items-center justify-between gap-3 py-4">
        <div>
          <p class="font-semibold">Frigate</p>
          <p class="text-sm text-[var(--color-base-content)]/65">
            {t('system.stationHealth.lastImport')}: {imports?.lastSuccessfulImport
              ? formatDateTime(imports.lastSuccessfulImport)
              : t('common.unknown')}
          </p>
        </div>
        <StatusPill
          variant={imports?.enabled ? (imports.connected ? 'success' : 'warning') : 'neutral'}
          label={!imports
            ? t('common.unknown')
            : !imports.enabled
              ? t('system.stationHealth.notConfigured')
              : imports.connected
                ? t('health.status.healthy')
                : t('health.status.warning')}
        />
      </li>
      {#each inference?.models ?? [] as model (model.id)}
        {@const state = stationModelState(model, inference?.snapshotAtUnix ?? 0)}
        <li class="flex flex-wrap items-center justify-between gap-3 py-4">
          <div>
            <p class="font-semibold">{model.name}</p>
            <p class="text-sm text-[var(--color-base-content)]/65">
              {t('system.stationHealth.lastAudio')}: {model.health?.lastSuccessAtUnix
                ? formatDateTime(model.health.lastSuccessAtUnix * MILLISECONDS_PER_SECOND)
                : t('common.unknown')}
            </p>
          </div>
          <StatusPill
            variant={state === 'healthy'
              ? 'success'
              : state === 'critical'
                ? 'error'
                : state === 'warning'
                  ? 'warning'
                  : 'neutral'}
            label={state === 'paused'
              ? t('system.stationHealth.paused')
              : t(`health.status.${state}`)}
          />
        </li>
      {:else}
        <li class="py-4 text-sm text-[var(--color-base-content)]/65">
          {t('system.sections.inference')}: {t('common.ui.noData')}
        </li>
      {/each}
    </ul>
    <dl class="mt-4 grid grid-cols-2 gap-4 border-t border-[var(--border-100)] pt-4 text-sm">
      <div>
        <dt class="text-[var(--color-base-content)]/65">
          {t('system.stationHealth.importFailures')}
        </dt>
        <dd class="mt-1 font-semibold">
          {imports ? formatNumber(imports.failures) : t('common.unknown')}
        </dd>
      </div>
      <div>
        <dt class="text-[var(--color-base-content)]/65">{t('system.stationHealth.audioDrops')}</dt>
        <dd class="mt-1 font-semibold">
          {inference?.audio
            ? formatNumber(inference.audio.droppedChunksTotal)
            : t('common.unknown')}
        </dd>
      </div>
    </dl>
  </Card>
  <p class="text-sm text-[var(--color-base-content)]/65">{t('system.stationHealth.liveNote')}</p>
  <nav class="flex flex-wrap gap-4 text-sm" aria-label={t('system.stationHealth.pipeline')}>
    <a
      class="text-[var(--color-primary)] underline"
      href={buildAppUrl('/ui/settings/integrations?tab=frigate')}>{t('cameraLive.settings')}</a
    >
    <a class="text-[var(--color-primary)] underline" href={buildAppUrl('/ui/system/inference')}
      >{t('system.sections.inference')}</a
    >
    <a class="text-[var(--color-primary)] underline" href={buildAppUrl('/ui/system/health')}
      >{t('navigation.health')}</a
    >
  </nav>
</section>
