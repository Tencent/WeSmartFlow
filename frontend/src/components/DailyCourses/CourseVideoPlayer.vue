<template>
  <article class="cvp">
    <header>
      <div>
        <span class="cvp-eyebrow">VIDEO LESSON</span>
        <h2>先看视频，听懂这门课</h2>
      </div>
      <span v-if="video.duration" class="cvp-duration"
        >{{ duration }} · {{ video.height || 1080 }}p</span
      >
    </header>
    <p class="cvp-summary">
      {{ video.title || "课程讲解" }} · 看完可以继续阅读下方知识卡片
    </p>
    <video
      v-if="videoUrl"
      ref="player"
      :src="videoUrl"
      :poster="coverUrl"
      controls
      playsinline
      preload="metadata"
      class="cvp-video"
      @error="error = '播放失败，请重新加载视频'"
    />
    <button v-else class="cvp-start" :disabled="loading" @click="loadVideo">
      <img v-if="coverUrl" :src="coverUrl" alt="课程视频封面" />
      <span class="cvp-start-shade" />
      <span class="cvp-play">{{
        loading ? "正在加载视频…" : "播放课程讲解"
      }}</span>
      <small>独立编剧 · 配音讲解 · 已经人工审核</small>
    </button>
    <div v-if="error" class="cvp-error" role="alert">
      {{ error }}<button @click="loadVideo">重试</button>
    </div>
  </article>
</template>

<script setup>
import { computed, nextTick, onUnmounted, ref, watch } from "vue";
import { dailyCoursesApi } from "../../api/dailyCourses.js";

const props = defineProps({
  courseId: { type: String, required: true },
  video: { type: Object, required: true },
});
const player = ref(null);
const videoUrl = ref("");
const coverUrl = ref("");
const loading = ref(false);
const error = ref("");
const duration = computed(
  () =>
    `${Math.floor(props.video.duration / 60)}分${Math.round(props.video.duration % 60)}秒`,
);
let epoch = 0;
let controller = null;
function cleanup() {
  player.value?.pause();
  controller?.abort();
  for (const url of [videoUrl.value, coverUrl.value])
    if (url) URL.revokeObjectURL(url);
  videoUrl.value = "";
  coverUrl.value = "";
}
async function loadVideo() {
  if (loading.value) return;
  loading.value = true;
  error.value = "";
  const ticket = epoch;
  try {
    const url = await dailyCoursesApi.videoBlob(
      props.courseId,
      props.video.id,
      "video",
      controller.signal,
    );
    if (ticket !== epoch) {
      URL.revokeObjectURL(url);
      return;
    }
    if (videoUrl.value) URL.revokeObjectURL(videoUrl.value);
    videoUrl.value = url;
    await nextTick();
    if (ticket === epoch) player.value?.play().catch(() => {});
  } catch (failure) {
    if (ticket === epoch && failure.name !== "AbortError")
      error.value = failure.message;
  } finally {
    if (ticket === epoch) loading.value = false;
  }
}
watch(
  () => `${props.courseId}:${props.video.id}`,
  async () => {
    const ticket = ++epoch;
    cleanup();
    controller = new AbortController();
    loading.value = false;
    error.value = "";
    try {
      const url = await dailyCoursesApi.videoBlob(
        props.courseId,
        props.video.id,
        "cover",
        controller.signal,
      );
      if (ticket !== epoch) URL.revokeObjectURL(url);
      else coverUrl.value = url;
    } catch {
      if (ticket === epoch) coverUrl.value = "";
    }
  },
  { immediate: true },
);
onUnmounted(() => {
  epoch++;
  cleanup();
});
</script>

<style scoped>
.cvp {
  padding: 22px;
  background: var(--bg-card, #fff);
  border: 1px solid var(--border-color, #e2e8f0);
  border-radius: 18px;
  margin-bottom: 24px;
  box-shadow: 0 8px 30px #15275008;
}
.cvp header {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
}
.cvp-eyebrow {
  color: var(--primary, #6366f1);
  font-size: 10px;
  letter-spacing: 0.16em;
  font-weight: 700;
}
.cvp h2 {
  margin: 7px 0 0;
  font-size: 20px;
}
.cvp-summary {
  color: var(--text-muted, #64748b);
  font-size: 13px;
  margin: 12px 0 18px;
}
.cvp-duration {
  padding: 6px 10px;
  border-radius: 20px;
  background: #eef2ff;
  color: #6366f1;
  font-size: 12px;
}
.cvp-video {
  width: 100%;
  display: block;
  background: #05080f;
  border-radius: 12px;
  aspect-ratio: 16 / 9;
}
.cvp-start {
  width: 100%;
  aspect-ratio: 16 / 9;
  position: relative;
  border: 0;
  overflow: hidden;
  border-radius: 12px;
  background: linear-gradient(135deg, #0b1834, #14294b);
  color: white;
  cursor: pointer;
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: 14px;
}
.cvp-start img,
.cvp-start-shade {
  position: absolute;
  inset: 0;
  width: 100%;
  height: 100%;
  object-fit: cover;
}
.cvp-start-shade {
  background: #050d2366;
}
.cvp-play {
  z-index: 1;
  padding: 13px 24px;
  background: #ffffffed;
  color: #1e293b;
  font-size: 15px;
  font-weight: 600;
  border-radius: 40px;
  box-shadow: 0 5px 25px #0003;
}
.cvp-start small {
  z-index: 1;
  font-size: 12px;
  opacity: 0.85;
}
.cvp-error {
  margin-top: 12px;
  color: #b45309;
  font-size: 13px;
}
.cvp-error button {
  margin-left: 12px;
  cursor: pointer;
  border: 0;
  color: #6366f1;
  background: none;
}
@media (max-width: 600px) {
  .cvp {
    padding: 14px;
  }
  .cvp h2 {
    font-size: 17px;
  }
}
</style>
