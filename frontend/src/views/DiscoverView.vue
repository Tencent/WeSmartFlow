<template>
  <div class="discover-page">
    <div class="discover-bar">
      <div class="discover-bar-inner">
        <div class="discover-tabs" role="tablist" aria-label="发现内容切换">
          <button
            type="button"
            role="tab"
            class="discover-tab"
            :aria-selected="activeTab === 'series'"
            :class="{ active: activeTab === 'series' }"
            @click="switchTab('series')"
          >
            <svg
              width="14"
              height="14"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
            >
              <polygon points="23 7 16 12 23 17 23 7" />
              <rect x="1" y="5" width="15" height="14" rx="2" />
            </svg>
            <span>精品专题</span>
          </button>
          <button
            type="button"
            role="tab"
            class="discover-tab"
            :aria-selected="activeTab === 'hot'"
            :class="{ active: activeTab === 'hot' }"
            @click="switchTab('hot')"
          >
            <svg
              width="14"
              height="14"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
            >
              <path
                d="M12 2c.7 3.2-1.8 5.2-1.8 8.2 0 1.6 1.1 2.8 2.6 2.8 1.9 0 3.2-1.6 3.2-4 2.4 1.8 4 4.4 4 7.3A8 8 0 114 16.3c0-3.8 2.6-6.9 5.3-9.3.8-.7 1.9-2.2 2.7-5z"
              />
            </svg>
            <span>每日热点</span>
          </button>
          <button
            type="button"
            role="tab"
            class="discover-tab"
            :aria-selected="activeTab === 'worlds'"
            :class="{ active: activeTab === 'worlds' }"
            @click="switchTab('worlds')"
          >
            <svg
              width="14"
              height="14"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              stroke-width="2"
            >
              <circle cx="12" cy="12" r="10" />
              <line x1="2" y1="12" x2="22" y2="12" />
              <path
                d="M12 2a15.3 15.3 0 014 10 15.3 15.3 0 01-4 10 15.3 15.3 0 01-4-10 15.3 15.3 0 014-10z"
              />
            </svg>
            <span>互动世界</span>
          </button>
        </div>
      </div>
    </div>

    <div class="discover-body">
      <FeaturedSeriesView v-if="activeTab === 'series'" />
      <DailyCoursesView v-else-if="activeTab === 'hot'" />
      <ExploreView v-else />
    </div>
  </div>
</template>

<script setup>
import { computed, defineAsyncComponent } from "vue";
import { useRoute, useRouter } from "vue-router";
const FeaturedSeriesView = defineAsyncComponent(
  () => import("./FeaturedSeriesView.vue"),
);
const DailyCoursesView = defineAsyncComponent(
  () => import("./DailyCoursesView.vue"),
);
const ExploreView = defineAsyncComponent(() => import("./ExploreView.vue"));

const route = useRoute();
const router = useRouter();

const activeTab = computed(() => {
  const raw = String(route.query.tab || "").trim();
  if (raw === "hot" || raw === "daily") return "hot";
  if (raw === "worlds" || raw === "explore") return "worlds";
  return "series";
});

function switchTab(tab) {
  if (activeTab.value === tab) return;
  router.replace({ path: "/discover", query: { tab } });
}
</script>

<style scoped>
.discover-page {
  min-height: 100%;
  display: flex;
  flex-direction: column;
}

.discover-bar {
  position: sticky;
  top: 0;
  z-index: 10;
  background: color-mix(in srgb, var(--bg-base) 86%, transparent);
  backdrop-filter: blur(12px);
  border-bottom: 1px solid var(--border);
}

.discover-bar-inner {
  max-width: 1360px;
  margin: 0 auto;
  padding: 12px 32px;
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}

.discover-tabs {
  display: inline-flex;
  padding: 3px;
  gap: 2px;
  border: 1px solid var(--border);
  border-radius: var(--radius-full);
  background: var(--bg-card);
}

.discover-tab {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 6px 16px;
  border: 0;
  border-radius: var(--radius-full);
  background: transparent;
  color: var(--text-secondary);
  font-size: 13px;
  font-weight: 500;
  font-family: inherit;
  cursor: pointer;
  transition: var(--transition);
}

.discover-tab:hover {
  color: var(--text-primary);
}

.discover-tab.active {
  background: var(--brand-dim);
  color: var(--brand-light);
  box-shadow: inset 0 0 0 1px rgba(99, 102, 241, 0.25);
}

.discover-body {
  flex: 1;
  min-width: 0;
}

.discover-body :deep(.dc-page),
.discover-body :deep(.explore-page) {
  padding-top: 22px;
}

.discover-body :deep(.explore-page) {
  max-width: 1360px;
  margin: 0 auto;
}

@media (max-width: 700px) {
  .discover-bar-inner {
    padding: 10px 14px;
  }
}
</style>
