import { createApp } from "vue";
import { createRouter, createWebHashHistory } from "vue-router";
import App from "./App.vue";
import "./style.css";

const Login = () => import("./views/LoginView.vue");
const Landing = () => import("./views/LandingView.vue");
const GitHubCallback = () => import("./views/GitHubCallback.vue");
const AdminLogin = () => import("./views/AdminLoginView.vue");
const AdminConsole = () => import("./views/AdminConsoleView.vue");
const Brain = () => import("./views/BrainView.vue");
const Chat = () => import("./views/ChatView.vue");
const Discover = () => import("./views/DiscoverView.vue");
const Immersive = () => import("./views/ImmersiveView.vue");
const VideoLearning = () => import("./views/VideoLearningView.vue");
const Quiz = () => import("./views/QuizView.vue");
const DailyCourseDetail = () => import("./views/DailyCourseDetailView.vue");
const Documents = () => import("./views/DocumentsView.vue");
const Sessions = () => import("./views/SessionsView.vue");
const Profile = () => import("./views/ProfileView.vue");
const Settings = () => import("./views/SettingsView.vue");
const AdminKg = () => import("./views/AdminKgView.vue");

const routes = [
  { path: "/login", component: Login, meta: { public: true } },
  {
    path: "/auth/github/callback",
    component: GitHubCallback,
    meta: { public: true },
  },
  // Admin 审核台（独立账号体系，public 表示不走普通用户守卫）
  {
    path: "/admin/login",
    component: AdminLogin,
    meta: { public: true, admin: true },
  },
  {
    path: "/admin",
    component: () => import("./components/Admin/AdminLayout.vue"),
    meta: { public: true, admin: true },
    children: [
      { path: "", redirect: "/admin/users" },
      { path: "console", redirect: "/admin/credit-cards" },
      { path: "users", component: () => import("./views/AdminUsersView.vue") },
      {
        path: "users/:id",
        component: () => import("./views/AdminUserDetailView.vue"),
      },
      { path: "credit-cards", component: AdminConsole },
      { path: "kg", component: AdminKg },
      {
        path: "daily-courses",
        component: () => import("./views/AdminDailyCoursesView.vue"),
      },
      {
        path: "daily-feedback",
        component: () => import("./views/AdminDailyFeedbackView.vue"),
      },
    ],
  },
  { path: "/", component: Landing, meta: { public: true, standalone: true } },
  // 旧“今日学习”已下线，重定向至学习主入口
  { path: "/dashboard", redirect: "/chat" },
  { path: "/graph", component: Brain },
  // /knowledge 重定向到 /graph，保持旧链接可用，保留 query 参数
  {
    path: "/knowledge",
    redirect: (to) => ({ path: "/graph", query: to.query }),
  },
  { path: "/chat", component: Chat },
  { path: "/discover", component: Discover },
  {
    path: "/explore",
    redirect: (to) => ({
      path: "/discover",
      query: { ...to.query, tab: "worlds" },
    }),
  },
  { path: "/immersive", component: Immersive },
  { path: "/video-learning", component: VideoLearning },
  { path: "/quiz", component: Quiz },
  { path: "/sessions", component: Sessions },
  {
    path: "/daily",
    redirect: (to) => ({
      path: "/discover",
      query: { ...to.query, tab: "hot" },
    }),
  },
  { path: "/daily/:id", component: DailyCourseDetail },
  // 每日简报已升级为每日热点，旧链接保持可用
  {
    path: "/brief",
    redirect: (to) => ({
      path: "/discover",
      query: { ...to.query, tab: "hot" },
    }),
  },
  { path: "/documents", component: Documents },
  { path: "/profile", component: Profile },
  { path: "/settings", component: Settings },
  // 账户额度与微信助手已统一收编进设置页，旧链接保持兼容
  {
    path: "/account",
    redirect: (to) => ({
      path: "/settings",
      query: { ...to.query, tab: "account" },
    }),
  },
  {
    path: "/weclaw",
    redirect: (to) => ({
      path: "/settings",
      query: { ...to.query, tab: "weclaw" },
    }),
  },
  // 常用别名与未知路径兜底，避免误输入地址出现空白页
  { path: "/brain", redirect: "/graph" },
  { path: "/:pathMatch(.*)*", redirect: "/chat" },
];

const router = createRouter({
  history: createWebHashHistory(),
  routes,
});

// GitHub OAuth 回调处理：
// GitHub 回调 URL 格式为 http://localhost:5173/?code=xxx
// 由于使用 hash 模式，需要在应用启动时检测 URL query 中的 code 参数
// 并重定向到 hash 路由 /#/auth/github/callback?code=xxx
(function handleGitHubOAuthRedirect() {
  const urlParams = new URLSearchParams(window.location.search);
  const code = urlParams.get("code");
  if (code && !window.location.hash.includes("/auth/github/callback")) {
    // 清除 URL 中的 query 参数，跳转到 hash 路由
    window.location.replace(
      `${window.location.pathname}#/auth/github/callback?code=${encodeURIComponent(code)}&state=${encodeURIComponent(urlParams.get("state") || "")}`,
    );
  }
})();

// 路由守卫：未登录跳转到登录页
router.beforeEach((to) => {
  // ── Admin 路由独立守卫（不依赖 wesmartflow-token）──
  if (to.meta.admin) {
    const adminToken = localStorage.getItem("wesmartflow-admin-token");
    if (to.path === "/admin/login") {
      if (adminToken) return "/admin/users";
      return; // 未登录可访问登录页
    }
    // 其它 admin 子页必须有 admin token
    if (!adminToken) return "/admin/login";
    return;
  }

  // ── 普通用户路由守卫 ──
  const token = localStorage.getItem("wesmartflow-token");
  if (!to.meta.public && !token) {
    return "/login";
  }
  // 已登录时访问登录页，跳转到首页
  if (to.path === "/login" && token) {
    return "/chat";
  }
});

createApp(App).use(router).mount("#app");
