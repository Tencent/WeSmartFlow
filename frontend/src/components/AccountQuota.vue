<template>
  <section class="account-quota">
    <div v-if="quotaLoaded" class="quota-overview card">
      <div class="quota-header">
        <span class="quota-title">账户额度</span>
        <span class="wallet-badge">跨月保留</span>
      </div>
      <div class="wallet-balance-row">
        <div>
          <strong class="wallet-number">{{
            formatCredits(wallet.remaining)
          }}</strong><span class="wallet-unit">可用积分</span>
        </div>
        <span class="quota-hint"
          >本月已用 {{ formatCredits(wallet.used) }}</span
        >
      </div>
      <div
        class="wallet-progress"
        role="progressbar"
        aria-label="可用积分"
        :aria-valuenow="Math.max(0, wallet.remaining || 0)"
        :aria-valuemax="walletCapacity"
        :aria-valuemin="0"
        :aria-valuetext="`${formatCredits(wallet.remaining)} 积分可用`"
      >
        <div
          class="wallet-progress-fill"
          :class="{ 'is-low': walletPercent < 20 }"
          :style="{ width: walletPercent + '%' }"
        />
      </div>
      <div class="wallet-scale">
        <span>0</span><span>{{ formatCredits(walletCapacity) }} 积分</span>
      </div>
      <p v-if="wallet.balance < 0" class="wallet-note">
        待抵扣 {{ formatCredits(-wallet.balance) }} 积分，后续赠送将优先抵扣。
      </p>
      <p class="wallet-note">
        注册赠送
        {{ formatCredits(wallet.signup_credits) }} 积分；次月起每月补充最多
        {{ formatCredits(wallet.monthly_credits) }}，补至
        {{ formatCredits(wallet.monthly_cap) }}。
      </p>
      <div class="credit-card-box">
        <div class="credit-card-copy">
          <strong>兑换积分卡</strong>
          <span>输入管理员发放的兑换码，可增加积分或重置可用积分。</span>
        </div>
        <div class="credit-card-actions">
          <input
            v-model="creditCardCode"
            class="form-input credit-card-input"
            placeholder="输入积分卡兑换码"
            @keyup.enter="redeemCreditCard"
          />
          <button
            class="btn btn-primary btn-sm"
            :disabled="redeemingCard || !creditCardCode.trim()"
            @click="redeemCreditCard"
          >
            {{ redeemingCard ? "兑换中..." : "兑换" }}
          </button>
        </div>
        <div
          v-if="creditCardMessage"
          class="status-hint"
          :class="creditCardStatus"
        >
          {{ creditCardMessage }}
        </div>
      </div>
      <div class="wallet-reward">
        <div class="wallet-reward-copy">
          <a
            href="https://github.com/Tencent/WeSmartFlow"
            target="_blank"
            rel="noopener noreferrer"
            >Star WeSmartFlow</a
          >
          <span
            >额外获得
            {{ formatCredits(wallet.github_reward_credits) }} 积分</span
          >
        </div>
        <span v-if="wallet.github_reward_claimed" class="wallet-claimed"
          >✓ 已领取</span
        >
        <button
          v-else
          class="wallet-claim-button"
          :disabled="rewardLoading"
          @click="claimGithubReward"
        >
          {{
            rewardLoading
              ? "正在跳转…"
              : wallet.github_linked
                ? "验证并领取"
                : "绑定 GitHub 并领取"
          }}
        </button>
      </div>
      <p v-if="rewardMessage" class="wallet-note" role="status">
        {{ rewardMessage }}
      </p>
      <details class="wallet-history" @toggle="onHistoryToggle">
        <summary>积分明细</summary>
        <CreditAnalytics v-if="historyOpened" />
        <div class="wallet-flow-title">积分入账（充值 / 赠送）</div>
        <p v-if="!wallet.transactions?.length" class="wallet-note">
          暂无入账记录
        </p>
        <div
          v-for="(entry, index) in wallet.transactions"
          :key="index"
          class="wallet-entry"
        >
          <div>
            <span>{{ transactionLabel(entry.kind) }}</span><time>{{
              new Date(entry.created_at).toLocaleString()
            }}</time>
          </div>
          <span
            class="wallet-entry-amount"
            :class="{ 'is-gain': entry.amount > 0 }"
            >{{ entry.amount > 0 ? "+" : entry.amount < 0 ? "−" : ""
            }}{{ formatCredits(Math.abs(entry.amount)) }}</span
          >
        </div>
      </details>
    </div>
  </section>
</template>

<script setup>
import { ref, onMounted, computed } from "vue";
import { settingsApi, authApi } from "@/api";
import { useAuth } from "@/composables/useAuth.js";
import CreditAnalytics from "@/components/CreditAnalytics.vue";

const historyOpened = ref(false); // 首次展开“积分明细”时才加载图表
function onHistoryToggle(event) {
  if (event.target.open) historyOpened.value = true;
}
const quotaLoaded = ref(false);
const wallet = ref({ remaining: 0, used: 0, transactions: [] });
const rewardLoading = ref(false);
const { user } = useAuth();
const rewardMessage = ref("");
const creditCardCode = ref("");
const redeemingCard = ref(false);
const creditCardStatus = ref("idle");
const creditCardMessage = ref("");
const formatCredits = (credits) => Number(credits || 0).toLocaleString("zh-CN");
const walletCapacity = computed(() =>
  Math.max(
    Number(wallet.value.signup_credits || 5000000) +
      (wallet.value.github_reward_claimed
        ? Number(wallet.value.github_reward_credits || 0)
        : 0),
    Number(wallet.value.remaining || 0),
  ),
);
const walletPercent = computed(() =>
  Math.min(
    100,
    Math.max(
      0,
      (Number(wallet.value.remaining || 0) / walletCapacity.value) * 100,
    ),
  ),
);

const transactionLabel = (kind) =>
  ({
    signup: "注册/迁移赠送",
    monthly: "月度补充",
    github_star: "GitHub Star 奖励",
    credit_card_add: "积分卡充值",
    credit_card_reset: "积分卡重置",
    usage: "API 消费",
  })[kind] || kind;
async function claimGithubReward() {
  rewardLoading.value = true;
  rewardMessage.value = "";
  try {
    const { authorize_url } = await authApi.getGitHubAuthorizeUrl(true);
    sessionStorage.setItem("github-oauth-purpose", "reward");
    window.location.href = authorize_url;
  } catch (error) {
    rewardMessage.value = error.message;
    rewardLoading.value = false;
  }
}

async function redeemCreditCard() {
  const code = creditCardCode.value.trim();
  if (!code) return;
  redeemingCard.value = true;
  creditCardStatus.value = "idle";
  creditCardMessage.value = "";
  try {
    const data = await settingsApi.redeemCreditCard(code);
    const value =
      data.mode === "reset" ? data.card_amount : Math.abs(data.amount || 0);
    const verb = data.mode === "reset" ? "已重置为" : "已增加";
    creditCardStatus.value = "success";
    creditCardMessage.value = `${verb} ${formatCredits(value)} 积分，当前可用 ${formatCredits(data.remaining)} 积分。`;
    creditCardCode.value = "";
    await loadQuota();
  } catch (error) {
    creditCardStatus.value = "error";
    creditCardMessage.value = error.message || "兑换失败";
  } finally {
    redeemingCard.value = false;
  }
}

// 加载用量数据
async function loadQuota() {
  try {
    const data = await settingsApi.getQuota();
    wallet.value = data;
    const key = `github-reward:${user.value?.id || user.value?.user_id || ""}`;
    rewardMessage.value = (sessionStorage.getItem(key) || "").replace(
      "Star 奖励 5 元已到账。",
      "Star 奖励 5,000,000 积分已到账。",
    );
    sessionStorage.removeItem(key);
    quotaLoaded.value = true;
  } catch (e) {
    if (e?.status === 401) return;
    console.error("加载用量数据失败", e);
  }
}

onMounted(loadQuota);
</script>

<style scoped>
.wallet-badge {
  margin-left: auto;
  padding: 3px 9px;
  border-radius: 20px;
  font-size: 11px;
  color: var(--text-secondary);
  background: var(--bg-base);
}
.wallet-balance-row {
  display: flex;
  align-items: baseline;
  justify-content: space-between;
  gap: 12px;
  margin: 20px 0 16px;
  flex-wrap: wrap;
}
.wallet-balance-row > div {
  display: inline-flex;
  align-items: baseline;
  gap: 10px;
}
.wallet-number {
  font-size: 32px;
  font-weight: 650;
  letter-spacing: -1px;
  font-variant-numeric: tabular-nums;
}
.wallet-unit {
  font-size: 12px;
  color: var(--text-muted);
}
.wallet-progress {
  height: 9px;
  border-radius: 20px;
  overflow: hidden;
  background: var(--border);
}
.wallet-progress-fill {
  height: 100%;
  border-radius: inherit;
  background: var(--accent, #6366f1);
  transition: width 0.3s ease;
}
.wallet-progress-fill.is-low {
  background: var(--orange, #d99b45);
}
.wallet-scale {
  display: flex;
  justify-content: space-between;
  margin-top: 7px;
  font-size: 11px;
  color: var(--text-muted);
}
.wallet-note {
  margin: 14px 0 0;
  font-size: 12px;
  line-height: 1.7;
  color: var(--text-muted);
}
.wallet-reward {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-top: 20px;
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: 12px;
}
.wallet-reward-copy {
  display: flex;
  flex-direction: column;
  gap: 5px;
}
.wallet-reward-copy a {
  font-size: 13px;
  font-weight: 600;
  color: var(--text-primary);
  text-decoration: none;
}
.wallet-reward-copy a:hover {
  text-decoration: underline;
}
.wallet-reward-copy span {
  font-size: 12px;
  color: var(--text-muted);
}
.wallet-claim-button {
  flex-shrink: 0;
  padding: 8px 14px;
  border: 1px solid var(--border);
  border-radius: 8px;
  background: var(--bg-base);
  color: var(--text-primary);
  font: inherit;
  font-size: 12px;
  cursor: pointer;
}
.wallet-claim-button:hover {
  border-color: var(--accent, #6366f1);
}
.wallet-claim-button:disabled {
  opacity: 0.55;
  cursor: wait;
}
.credit-card-box {
  margin-top: 18px;
  padding: 16px;
  border: 1px solid var(--border);
  border-radius: 12px;
  background: var(--bg-hover);
}
.credit-card-copy {
  display: flex;
  flex-direction: column;
  gap: 5px;
  margin-bottom: 12px;
}
.credit-card-copy strong {
  font-size: 13px;
  color: var(--text-primary);
}
.credit-card-copy span {
  font-size: 12px;
  color: var(--text-muted);
}
.credit-card-actions {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
}
.credit-card-input {
  flex: 1;
  min-width: 220px;
  height: 36px;
  padding: 0 12px;
  border: 1px solid var(--border);
  border-radius: var(--radius-sm, 8px);
  background: var(--bg-base);
  color: var(--text-primary);
  font-family: inherit;
  font-size: 13px;
  outline: none;
  transition:
    border-color 0.15s ease,
    box-shadow 0.15s ease;
}
.credit-card-input::placeholder {
  color: var(--text-dim);
}
.credit-card-input:focus {
  border-color: var(--brand, #6366f1);
  box-shadow: 0 0 0 3px var(--brand-dim, rgba(99, 102, 241, 0.15));
}
.status-hint {
  margin-top: 10px;
  font-size: 12px;
  line-height: 1.5;
  color: var(--text-secondary);
}
.status-hint.success {
  color: var(--green, #10b981);
}
.status-hint.error {
  color: var(--red, #ef4444);
}
.wallet-claimed {
  font-size: 12px;
  color: var(--text-secondary);
  white-space: nowrap;
}
.wallet-history {
  margin-top: 18px;
  font-size: 12px;
  color: var(--text-secondary);
}
.wallet-history summary {
  cursor: pointer;
  padding: 4px 0;
}
.wallet-flow-title {
  margin-top: 18px;
  padding-top: 14px;
  border-top: 1px solid var(--border);
  font-weight: 700;
  color: var(--text-primary);
}
.wallet-entry {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 0;
  border-bottom: 1px solid var(--border);
}
.wallet-entry > div {
  display: flex;
  flex-direction: column;
  gap: 4px;
}
.wallet-entry time {
  color: var(--text-muted);
  font-size: 11px;
}
.wallet-entry-amount {
  font-variant-numeric: tabular-nums;
  white-space: nowrap;
}
.wallet-entry-amount.is-gain {
  color: var(--accent, #6366f1);
}
@media (max-width: 480px) {
  .wallet-number {
    font-size: 27px;
  }
  .wallet-reward {
    align-items: flex-start;
    flex-direction: column;
    gap: 12px;
  }
}
@media (prefers-reduced-motion: reduce) {
  .wallet-progress-fill {
    transition: none;
  }
}

.quota-overview {
  padding: 18px 22px;
  margin-bottom: 16px;
}
.quota-header {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 14px;
  color: var(--text-secondary);
}
.quota-title {
  font-size: 13px;
  font-weight: 700;
  color: var(--text-primary);
}
.quota-hint {
  font-size: 11px;
  color: var(--text-dim);
  margin-left: auto;
}
.quota-bars {
  display: flex;
  gap: 16px;
}
.quota-item {
  flex: 1;
  min-width: 0;
}
.qi-label {
  display: flex;
  align-items: center;
  gap: 6px;
  margin-bottom: 6px;
  font-size: 12px;
}
.qi-icon {
  display: flex;
  align-items: center;
  color: var(--text-muted);
}
.qi-name {
  font-weight: 600;
  color: var(--text-secondary);
}
.qi-count {
  margin-left: auto;
  font-size: 11px;
  color: var(--text-muted);
  font-family: "Fira Code", monospace;
}
.qi-badge {
  margin-left: auto;
  font-size: 10px;
  padding: 1px 6px;
  border-radius: 8px;
  font-weight: 600;
}
.qi-badge.unlimited {
  background: var(--green-dim);
  color: var(--green);
}
.qi-bar-track {
  height: 6px;
  background: var(--bg-hover);
  border-radius: 3px;
  overflow: hidden;
}
.qi-bar-fill {
  height: 100%;
  border-radius: 3px;
  transition: width 0.6s ease;
}
.qi-bar-fill.bar-ok {
  background: linear-gradient(90deg, #6366f1, #818cf8);
}
.qi-bar-fill.bar-warn {
  background: linear-gradient(90deg, #f59e0b, #fbbf24);
}
.qi-bar-fill.bar-danger {
  background: linear-gradient(90deg, #ef4444, #f87171);
}
.qi-bar-fill.unlimited-bar {
  background: linear-gradient(90deg, #10b981, #34d399);
  opacity: 0.5;
}

/* Data stats */
</style>
