import assert from "node:assert/strict";
import test from "node:test";
import {
  GROUPS,
  SECRET_FIELDS,
  clearPayload,
  groupOfSecret,
  groupPayload,
} from "../src/features/settings/settingsGroups.js";

test("groups mirror the backend contract", () => {
  assert.deepEqual(GROUPS.llm, ["llm_api_key", "llm_base_url", "llm_model"]);
  assert.deepEqual(GROUPS.search, ["tavily_api_key"]);
  assert.deepEqual(SECRET_FIELDS, [
    "llm_api_key",
    "tavily_api_key",
    "img_api_key",
    "tts_api_key",
  ]);
  assert.equal(groupOfSecret("img_api_key"), "image");
});

test("payload only carries its own group; blank secret means keep saved", () => {
  const form = {
    llm_api_key: "",
    llm_base_url: " https://u.example/v1 ",
    llm_model: "m",
    tavily_api_key: "tvly-x",
  };
  assert.deepEqual(groupPayload("llm", form), {
    llm_base_url: "https://u.example/v1",
    llm_model: "m",
  });
  assert.deepEqual(groupPayload("search", form), { tavily_api_key: "tvly-x" });
  // 非密钥字段为空也要提交（= 清除该字段）
  assert.deepEqual(groupPayload("tts", { tts_api_key: "k" }), {
    tts_api_key: "k",
    tts_base_url: "",
    tts_model: "",
    tts_voice: "",
  });
});

test("clear payload empties the whole group", () => {
  assert.deepEqual(clearPayload("image"), {
    img_api_key: "",
    img_base_url: "",
    img_model: "",
  });
});
