<script lang="ts">
  import { cn } from '$lib/utils/cn';
  import SearchBox from '$lib/desktop/components/ui/SearchBox.svelte';
  import QuietHoursIndicator from '$lib/desktop/components/ui/QuietHoursIndicator.svelte';
  import AudioLevelIndicator from '$lib/desktop/components/ui/AudioLevelIndicator.svelte';
  import NotificationBell from '$lib/desktop/components/ui/NotificationBell.svelte';
  import HeaderSettingsMenu from '$lib/desktop/components/ui/HeaderSettingsMenu.svelte';
  import { navigation } from '$lib/stores/navigation.svelte';
  import {
    Menu,
    LayoutDashboard,
    BarChart3,
    Settings,
    Camera,
    Bird,
    CalendarDays,
    Search,
    ListChecks,
    Activity,
    Info,
  } from '@lucide/svelte';
  import { t } from '$lib/i18n';

  interface Props {
    title?: string;
    currentPage?: string;
    showSidebarToggle?: boolean;
    showSearch?: boolean;
    showAudioLevel?: boolean;
    showNotifications?: boolean;
    debugMode?: boolean;
    securityEnabled?: boolean;
    accessAllowed?: boolean;
    onSidebarToggle?: () => void;
    onSearch?: (_query: string) => void;
    onNavigate?: (_url: string) => void;
    className?: string;
  }

  let {
    title = 'Dashboard',
    currentPage = 'dashboard',
    showSidebarToggle = true,
    showSearch = true,
    showAudioLevel = true,
    showNotifications = true,
    debugMode = false,
    securityEnabled = false,
    accessAllowed = true,
    onSidebarToggle,
    onSearch,
    onNavigate,
    className = '',
  }: Props = $props();

  const PAGE_ICONS = [
    { prefix: 'analytics/', icon: BarChart3 },
    { prefix: 'settings', icon: Settings },
    { prefix: 'cameras', icon: Camera },
    { prefix: 'calendar', icon: CalendarDays },
    { prefix: 'species', icon: Bird },
    { prefix: 'search', icon: Search },
    { prefix: 'detections', icon: ListChecks },
    { prefix: 'system', icon: Activity },
    { prefix: 'about', icon: Info },
  ];
  const PageIcon = $derived(
    PAGE_ICONS.find(item => currentPage.startsWith(item.prefix))?.icon ?? LayoutDashboard
  );

  // Handle sidebar toggle
  function handleSidebarToggle() {
    if (onSidebarToggle) {
      onSidebarToggle();
    } else {
      // Default behavior - toggle drawer checkbox if it exists
      const drawer = document.getElementById('my-drawer');
      if (drawer instanceof HTMLInputElement) {
        drawer.checked = !drawer.checked;
      }
    }
  }

  // Handle search queries (quick search functionality)
  function handleSearch(query: string) {
    if (onSearch) {
      onSearch(query);
    }
  }

  // Handle navigation (including search results navigation)
  function handleNavigate(url: string) {
    if (onNavigate) {
      onNavigate(url);
    } else {
      // Fallback to navigation store for proxy-aware navigation
      navigation.navigate(url);
    }
  }
</script>

<header
  class={cn(
    'app-header col-span-12 grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-3 rounded-2xl border border-[var(--border-100)] bg-[var(--color-base-100)] px-4 py-3 my-4 shadow-sm xl:grid-cols-[minmax(0,1fr)_minmax(15rem,28rem)_auto]',
    className
  )}
>
  <!-- Left section: Sidebar toggle and title -->
  <div class="order-1 flex min-w-0 items-center gap-3">
    {#if showSidebarToggle}
      <button
        onclick={handleSidebarToggle}
        class="inline-flex items-center justify-center rounded-lg p-0 sm:p-1 text-[var(--color-base-content)] transition-colors duration-150 hover:bg-[var(--color-base-content)]/10 lg:hidden"
        aria-label={t('navigation.toggleSidebar')}
      >
        <Menu class="size-6" />
      </button>
    {/if}

    <span
      class="hidden md:inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-[var(--color-primary)]/10 text-[var(--color-primary)]"
      aria-hidden="true"><PageIcon size={21} /></span
    >
    <h1 class="truncate text-lg font-semibold tracking-tight xl:text-xl" {title}>
      {title}
    </h1>
  </div>

  <!-- Center section: Search box -->
  {#if showSearch}
    <SearchBox
      {currentPage}
      showOnPages={[currentPage.toLowerCase()]}
      fullWidth
      placeholder={t('navigation.quickSearch')}
      className="order-3 col-span-2 min-w-0 xl:order-2 xl:col-span-1"
      onSearch={handleSearch}
      onNavigate={handleNavigate}
    />
  {/if}

  <!-- Right section: Action items -->
  <div class="order-2 flex shrink-0 items-center justify-end gap-2 xl:order-3">
    <QuietHoursIndicator />

    {#if showAudioLevel}
      <AudioLevelIndicator />
    {/if}

    {#if showNotifications}
      <NotificationBell
        {debugMode}
        onNavigateToNotifications={() => handleNavigate('/ui/notifications')}
      />
    {/if}

    <HeaderSettingsMenu {securityEnabled} {accessAllowed} className="hidden md:block" />
  </div>
</header>

<style>
  /* Ensure header maintains minimum height */
  header {
    min-height: 3rem;
  }
</style>
