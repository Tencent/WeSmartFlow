<template>
  <!-- 首页 / 登录页 / Admin 审核台：全屏展示 -->
  <router-view v-if="isStandalonePage" />

  <!-- 主布局：侧边栏 + 内容区 -->
  <div
    v-else
    class="app-layout"
    :class="{ 'sidebar-collapsed': sidebarCollapsed }"
  >
    <aside class="sidebar">
      <!-- Logo -->
      <div class="sidebar-logo">
        <div class="logo-mark">
          <img src="/logo.png" alt="Logo" class="logo-img" />
        </div>
        <div class="logo-text">
          <div class="logo-name">WeSmartFlow</div>
          <div class="logo-tagline">本地知识大脑</div>
        </div>
        <button
          class="collapse-btn"
          :title="sidebarCollapsed ? '展开菜单' : '收起菜单'"
          @click="sidebarCollapsed = !sidebarCollapsed"
        >
          <svg
            width="13"
            height="13"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2.2"
          >
            <polyline v-if="!sidebarCollapsed" points="15 18 9 12 15 6" />
            <polyline v-else points="9 18 15 12 9 6" />
          </svg>
        </button>
      </div>

      <!-- Nav：奥卡姆剃刀 4 项平铺主导航 -->
      <nav class="sidebar-nav">
        <router-link
          v-for="item in mainNav"
          :key="item.path"
          :to="item.path"
          class="nav-item"
          :class="{ 'is-active': isNavActive(item) }"
          :title="sidebarCollapsed ? item.label : ''"
        >
          <span class="nav-icon" v-html="item.icon" />
          <span class="nav-label">{{ item.label }}</span>
        </router-link>
      </nav>

      <!-- 底部：设置 + 主题 + 个人 + 退出 -->
      <div class="sidebar-footer">
        <router-link
          to="/settings"
          class="nav-item footer-nav-item"
          :class="{ 'is-active': route.path === '/settings' }"
          :title="sidebarCollapsed ? '设置' : ''"
        >
          <span class="nav-icon" v-html="settingsIcon" />
          <span class="nav-label">设置</span>
        </router-link>
        <!-- 主题切换 -->
        <button
          class="theme-toggle"
          :title="sidebarCollapsed ? (isDark ? '深色' : '浅色') : ''"
          @click="toggleTheme"
        >
          <div class="tt-track" :class="{ light: !isDark }">
            <div class="tt-thumb">
              <svg
                v-if="!isDark"
                width="10"
                height="10"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="2.5"
              >
                <circle cx="12" cy="12" r="5" />
                <line x1="12" y1="1" x2="12" y2="3" />
                <line x1="12" y1="21" x2="12" y2="23" />
                <line x1="4.22" y1="4.22" x2="5.64" y2="5.64" />
                <line x1="18.36" y1="18.36" x2="19.78" y2="19.78" />
                <line x1="1" y1="12" x2="3" y2="12" />
                <line x1="21" y1="12" x2="23" y2="12" />
                <line x1="4.22" y1="19.78" x2="5.64" y2="18.36" />
                <line x1="18.36" y1="5.64" x2="19.78" y2="4.22" />
              </svg>
              <svg
                v-else
                width="10"
                height="10"
                viewBox="0 0 24 24"
                fill="none"
                stroke="currentColor"
                stroke-width="2.5"
              >
                <path d="M21 12.79A9 9 0 1111.21 3 7 7 0 0021 12.79z" />
              </svg>
            </div>
          </div>
          <span class="tt-label">{{ isDark ? "深色" : "浅色" }}</span>
        </button>

        <!-- User -->
        <router-link
          to="/profile"
          class="sidebar-user"
          :title="sidebarCollapsed ? userName : ''"
        >
          <div
            class="avatar"
            style="width: 30px; height: 30px; font-size: 12px; font-weight: 700"
          >
            {{ avatarChar }}
          </div>
          <div class="user-info">
            <div class="user-name">{{ userName }}</div>
            <div class="user-sub">
              <span
                class="badge badge-brand"
                style="font-size: 10px; padding: 1px 6px"
                >Pro</span
              >
            </div>
          </div>
          <svg
            width="13"
            height="13"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="2"
            style="color: var(--text-dim); flex-shrink: 0"
          >
            <polyline points="9 18 15 12 9 6" />
          </svg>
        </router-link>

        <!-- 登出 -->
        <button
          class="logout-btn"
          :title="sidebarCollapsed ? '退出登录' : ''"
          @click="handleLogout"
        >
          <svg
            width="15"
            height="15"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            stroke-width="1.8"
          >
            <path d="M9 21H5a2 2 0 01-2-2V5a2 2 0 012-2h4" />
            <polyline points="16 17 21 12 16 7" />
            <line x1="21" y1="12" x2="9" y2="12" />
          </svg>
          <span class="logout-label">退出登录</span>
        </button>
      </div>
    </aside>

    <!-- Main -->
    <main ref="mainContentRef" class="main-content">
      <router-view v-slot="{ Component }">
        <transition name="page" mode="out-in">
          <component :is="Component" />
        </transition>
      </router-view>
    </main>
  </div>
</template>

<script setup>
import { computed, onBeforeUnmount, onMounted, ref, watch } from "vue";

import { useRoute, useRouter } from "vue-router";
import { useTheme } from "./composables/useTheme.js";
import { useAuth } from "./composables/useAuth.js";
import { userApi } from "./api";

const route = useRoute();
const router = useRouter();
const { isDark, toggleTheme } = useTheme();
const {
  clearAuth,
  userName: authUserName,
  userProfile,
  isAuthenticated,
  setUserProfile,
} = useAuth();
const compactViewport = window.matchMedia("(max-width: 700px)");
const sidebarCollapsed = ref(compactViewport.matches);
const mainContentRef = ref(null);

watch(
  () => route.fullPath,
  () => {
    mainContentRef.value?.scrollTo({ top: 0, left: 0 });
    window.scrollTo(0, 0);
  },
);

function syncSidebarToViewport(event) {
  sidebarCollapsed.value = event.matches;
}

onMounted(() => {
  if (compactViewport.addEventListener)
    compactViewport.addEventListener("change", syncSidebarToViewport);
  else compactViewport.addListener(syncSidebarToViewport);
});

onBeforeUnmount(() => {
  if (compactViewport.removeEventListener)
    compactViewport.removeEventListener("change", syncSidebarToViewport);
  else compactViewport.removeListener(syncSidebarToViewport);
});

// 公开首页 / 登录页 / Admin 审核台 → 走全屏布局
const isLoginPage = computed(() => route.path === "/login");
const isStandalonePage = computed(
  () =>
    route.meta.standalone ||
    route.path === "/login" ||
    route.path.startsWith("/admin"),
);

// ── 用户信息（使用全局共享的 userProfile） ──────────────────────
const userName = computed(() => authUserName.value || "User");
const avatarChar = computed(() => {
  const name = userName.value || "U";
  return name.charAt(0).toUpperCase();
});

// 获取完整用户信息并同步到全局
async function fetchUserInfo() {
  try {
    const data = await userApi.getMe();
    setUserProfile(data);
  } catch (e) {
    if (e?.status === 401) return;
    console.error("获取用户信息失败", e);
  }
}

// 仅在登录态生效且尚未加载 profile 时拉取一次用户信息，避免每次路由切换重复请求 /api/user
// admin 路由下完全不碰普通用户 API，避免 401 把页面冲到 /login
const isAdminOrStandalone = computed(
  () => Boolean(route.meta.standalone) || route.path.startsWith("/admin"),
);
let userInfoFetchedForToken = "";

watch(
  () => [isLoginPage.value, isAuthenticated.value, isAdminOrStandalone.value],
  ([onLogin, authed, standalone]) => {
    if (!authed) {
      userInfoFetchedForToken = "";
      return;
    }
    if (onLogin || standalone) return;
    const currentToken = localStorage.getItem("wesmartflow-token") || "";
    if (userProfile.value && userInfoFetchedForToken === currentToken) return;
    userInfoFetchedForToken = currentToken;
    fetchUserInfo();
  },
  { immediate: true },
);

// 登出
function handleLogout() {
  clearAuth();
  router.replace("/login");
}

// 4 项平铺主导航：学习 → 发现 → 知识大脑 → 资料库
const mainNav = [
  {
    path: "/chat",
    label: "学习",
    matchPrefixes: ["/chat", "/immersive", "/video-learning", "/sessions"],
    icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M21 15a2 2 0 01-2 2H7l-4 4V5a2 2 0 012-2h14a2 2 0 012 2z"/></svg>`,
  },
  {
    path: "/discover",
    label: "发现",
    matchPrefixes: ["/discover", "/daily", "/explore"],
    icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="10"/><polygon points="16 8 14 14 8 16 10 10 16 8"/></svg>`,
  },
  {
    path: "/graph",
    label: "知识大脑",
    matchPrefixes: ["/graph", "/quiz"],
    icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="18" cy="5" r="3"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="19" r="3"/><line x1="8.59" y1="13.51" x2="15.42" y2="17.49"/><line x1="15.41" y1="6.51" x2="8.59" y2="10.49"/></svg>`,
  },
  {
    path: "/documents",
    label: "资料库",
    matchPrefixes: ["/documents"],
    icon: `<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M14 2H6a2 2 0 00-2 2v16a2 2 0 002 2h12a2 2 0 002-2V8z"/><polyline points="14 2 14 8 20 8"/><line x1="16" y1="13" x2="8" y2="13"/><line x1="16" y1="17" x2="8" y2="17"/><polyline points="10 9 9 9 8 9"/></svg>`,
  },
];

const settingsIcon = `<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 00.33 1.82l.06.06a2 2 0 010 2.83 2 2 0 01-2.83 0l-.06-.06a1.65 1.65 0 00-1.82-.33 1.65 1.65 0 00-1 1.51V21a2 2 0 01-4 0v-.09A1.65 1.65 0 009 19.4a1.65 1.65 0 00-1.82.33l-.06.06a2 2 0 01-2.83-2.83l.06-.06A1.65 1.65 0 004.68 15a1.65 1.65 0 00-1.51-1H3a2 2 0 010-4h.09A1.65 1.65 0 004.6 9a1.65 1.65 0 00-.33-1.82l-.06-.06a2 2 0 012.83-2.83l.06.06A1.65 1.65 0 009 4.68a1.65 1.65 0 001-1.51V3a2 2 0 014 0v.09a1.65 1.65 0 001 1.51 1.65 1.65 0 001.82-.33l.06-.06a2 2 0 012.83 2.83l-.06.06A1.65 1.65 0 0019.4 9a1.65 1.65 0 001.51 1H21a2 2 0 010 4h-.09a1.65 1.65 0 00-1.51 1z"/></svg>`;

function isNavActive(item) {
  return (item.matchPrefixes || [item.path]).some(
    (prefix) => route.path === prefix || route.path.startsWith(`${prefix}/`),
  );
}
</script>

<style scoped>
.app-layout {
  display: flex;
  height: 100vh;
  overflow: hidden;
}

/* Sidebar */
.sidebar {
  width: var(--sidebar-width);
  background: var(--bg-panel);
  border-right: 1px solid var(--border);
  display: flex;
  flex-direction: column;
  flex-shrink: 0;
  transition: width 0.22s cubic-bezier(0.4, 0, 0.2, 1);
  overflow: hidden;
}

/* 收缩状态 */
.sidebar-collapsed .sidebar {
  width: 56px;
}
.sidebar-collapsed .logo-text,
.sidebar-collapsed .nav-label,
.sidebar-collapsed .tt-label,
.sidebar-collapsed .user-info,
.sidebar-collapsed .sidebar-user > svg,
.sidebar-collapsed .logout-label {
  display: none;
}
.sidebar-collapsed .sidebar-logo {
  padding: 14px 12px;
  justify-content: center;
}
.sidebar-collapsed .collapse-btn {
  margin-left: 0;
}
.sidebar-collapsed .nav-item {
  justify-content: center;
  padding: 8px;
}
.sidebar-collapsed .nav-icon {
  opacity: 0.8;
}
.sidebar-collapsed .theme-toggle {
  justify-content: center;
  padding: 6px;
}
.sidebar-collapsed .sidebar-user {
  justify-content: center;
  padding: 7px;
}
.sidebar-collapsed .logout-btn {
  justify-content: center;
  padding: 7px;
}
.sidebar-collapsed .tt-track {
  flex-shrink: 0;
}

/* Logo */
.sidebar-logo {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 18px 16px 14px;
  border-bottom: 1px solid var(--border);
  position: relative;
}
.logo-text {
  flex: 1;
  min-width: 0;
  overflow: hidden;
}
.collapse-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  border-radius: 5px;
  background: transparent;
  border: none;
  cursor: pointer;
  color: var(--text-dim);
  flex-shrink: 0;
  margin-left: auto;
  transition: var(--transition);
}
.collapse-btn:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}
.logo-mark {
  width: 32px;
  height: 32px;
  border-radius: 8px;
  display: flex;
  align-items: center;
  justify-content: center;
  flex-shrink: 0;
  overflow: hidden;
}
.logo-img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  border-radius: 8px;
}
.logo-name {
  font-size: 13px;
  font-weight: 700;
  color: var(--text-primary);
  letter-spacing: -0.3px;
  line-height: 1.2;
}
.logo-tagline {
  font-size: 10px;
  color: var(--text-dim);
  margin-top: 1px;
  letter-spacing: 0.02em;
}

/* Nav */
.sidebar-nav {
  flex: 1;
  padding: 14px 10px;
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.nav-item {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 9px 12px;
  border-radius: var(--radius-md);
  border: 1px solid transparent;
  color: var(--text-secondary);
  text-decoration: none;
  transition: var(--transition);
  font-size: 13.5px;
  font-weight: 500;
}
.footer-nav-item {
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  font-size: 12.5px;
}
.nav-item:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}
.nav-item.router-link-active,
.nav-item.is-active {
  background: var(--brand-dim);
  color: var(--brand-light);
  border-color: rgba(99, 102, 241, 0.18);
}

.nav-icon {
  display: flex;
  align-items: center;
  opacity: 0.68;
  flex-shrink: 0;
}
.nav-item:hover .nav-icon,
.nav-item.router-link-active .nav-icon,
.nav-item.is-active .nav-icon {
  opacity: 1;
}
.nav-label {
  flex: 1;
}

/* Footer */
.sidebar-footer {
  border-top: 1px solid var(--border);
  padding: 8px;
  display: flex;
  flex-direction: column;
  gap: 2px;
}

/* Theme toggle */
.theme-toggle {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 6px 8px;
  border-radius: var(--radius-sm);
  background: transparent;
  border: none;
  cursor: pointer;
  transition: var(--transition);
  color: var(--text-secondary);
  width: 100%;
}
.theme-toggle:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}
.tt-track {
  width: 32px;
  height: 18px;
  border-radius: var(--radius-full);
  background: var(--bg-active);
  border: 1px solid var(--border-hover);
  position: relative;
  flex-shrink: 0;
  transition: var(--transition);
}
.tt-track.light {
  background: var(--brand-dim);
  border-color: var(--border-active);
}
.tt-thumb {
  position: absolute;
  top: 2px;
  left: 2px;
  width: 12px;
  height: 12px;
  border-radius: 50%;
  background: var(--text-muted);
  display: flex;
  align-items: center;
  justify-content: center;
  transition:
    transform 0.22s cubic-bezier(0.4, 0, 0.2, 1),
    background 0.18s;
  color: white;
}
.tt-track.light .tt-thumb {
  transform: translateX(14px);
  background: var(--brand);
}
.tt-label {
  font-size: 12px;
  font-weight: 500;
}

/* User */
.sidebar-user {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 8px;
  border-radius: var(--radius-sm);
  cursor: pointer;
  transition: var(--transition);
  text-decoration: none;
}
.sidebar-user:hover {
  background: var(--bg-hover);
}
.user-name {
  font-size: 12px;
  font-weight: 600;
  color: var(--text-primary);
}
.user-sub {
  margin-top: 1px;
}
.user-info {
  flex: 1;
  min-width: 0;
}

/* Logout */
.logout-btn {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 7px 10px;
  border-radius: var(--radius-sm);
  background: transparent;
  border: none;
  cursor: pointer;
  color: var(--text-muted);
  font-size: 12px;
  font-weight: 500;
  font-family: inherit;
  width: 100%;
  transition: var(--transition);
}
.logout-btn:hover {
  background: var(--red-dim);
  color: var(--red);
}

/* Main */
.main-content {
  flex: 1;
  min-width: 0;
  overflow-y: auto;
  background: var(--bg-base);
}

/* Page transition */
.page-enter-active,
.page-leave-active {
  transition: all 0.18s ease;
}
.page-enter-from {
  opacity: 0;
  transform: translateY(6px);
}
.page-leave-to {
  opacity: 0;
}
</style>
