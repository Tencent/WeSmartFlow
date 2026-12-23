"""Step 1 回归测试：编剧计算诊断修复、计算/渲染沙箱加固、多租户计费与内容安全审核。"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.checks import model_relations
from services.explainer_video.lab.director.core import tenant
from services.explainer_video.lab.director.render import calculation, sandbox
from services.explainer_video.lab.director import workflow


def test_compute_object_style_misuse_reports_nan_and_positional_signature():
    """12-02 真实故障：模型写 compute: x => x.a * x.b 时，必须明确指出 NaN 与位置参数签名。"""
    source = (
        "function buildModel(t,d,A){return A.model('kv-mem',{"
        "inputs:{layers:32,kv_heads:8,head_dim:128,seq_len:4096,bytes_per_elem:2},"
        "derived:{kv_bytes:{deps:['layers','kv_heads','head_dim','seq_len','bytes_per_elem'],"
        "compute:x=>2*x.layers*x.kv_heads*x.head_dim*x.seq_len*x.bytes_per_elem}}"
        "});}"
    )
    with pytest.raises(VideoError) as exc_info:
        calculation.evaluate(source, 0, [0])
    msg = str(exc_info.value)
    assert "got NaN" in msg
    assert "positional arguments" in msg
    assert "(layers, kv_heads, head_dim, seq_len, bytes_per_elem)" in msg


def test_compute_positional_args_succeeds():
    source = (
        "function buildModel(t,d,A){return A.model('kv-mem',{"
        "inputs:{layers:32,kv_heads:8,head_dim:128,seq_len:4096,bytes_per_elem:2},"
        "derived:{kv_bytes:{deps:['layers','kv_heads','head_dim','seq_len','bytes_per_elem'],"
        "compute:(layers,kv_heads,head_dim,seq_len,bytes_per_elem)=>"
        "2*layers*kv_heads*head_dim*seq_len*bytes_per_elem}}"
        "});}"
    )
    rows = calculation.evaluate(source, 0, [0])
    assert rows[0]["values"]["kv_bytes"] == 2 * 32 * 8 * 128 * 4096 * 2


def test_model_relation_failure_never_truncates_distinct_values_to_identical_text():
    """12-02 真实故障：0.69563728... 与 0.695637 差 2.8e-7 > tol=1e-8，不能再显示为 0.695637 equal 0.695637。"""
    exact = 0.695637284912
    expected = 0.695637
    rows = [
        {
            "id": "k_income",
            "relation": "equal",
            "left": {"node": "income_index"},
            "right": {"value": expected},
            "when": [0, 1],
        }
    ]
    state = {
        "seconds": 0,
        "calculation_model": "hdi",
        "models": {"hdi": {"values": {"income_index": exact}}},
        "model_bindings": {},
    }
    obs = model_relations.checks(rows, state, require_visual=False)
    assert len(obs) == 1
    assert obs[0]["status"] == "failed"  # 精度门禁绝不放宽
    evidence = obs[0]["evidence"]
    assert "0.695637284912" in evidence
    assert "diff=" in evidence and "tol=" in evidence


@pytest.mark.parametrize(
    "payload",
    [
        "function buildModel(t,d,A){const p=this.constructor.constructor('return process')();return A.model('x',{inputs:{a:1}});}",
        "function buildModel(t,d,A){const cp=require('child_process');return A.model('x',{inputs:{a:1}});}",
        "function buildModel(t,d,A){const proto=Object.getPrototypeOf(A);return A.model('x',{inputs:{a:1}});}",
        "function buildModel(t,d,A){while(true){}return A.model('x',{inputs:{a:1}});}",
        "function buildModel(t,d,A){const r=Math.random();return A.model('x',{inputs:{a:r}});}",
    ],
)
def test_calculation_ast_blocks_escape_and_unsafe_constructs(payload):
    with pytest.raises(VideoError, match="calculation source rejected"):
        calculation.validate_calculation_source(payload)


def test_docker_sandbox_command_is_networkless_readonly_and_minimal(tmp_path):
    work = tmp_path / "shot"
    work.mkdir()
    scripts = tmp_path / "render"
    scripts.mkdir()
    with (
        patch.dict(
            "os.environ",
            {
                "EXPLAINER_SANDBOX_MODE": "docker",
                "EXPLAINER_SANDBOX_IMAGE": "wesmartflow-render:latest",
            },
        ),
        patch.object(sandbox.shutil, "which", return_value="/usr/bin/docker"),
    ):
        cmd = sandbox.build_docker_command(
            ["node", "calculation.cjs"],
            ro_mounts=(scripts,),
            rw_mounts=(work,),
            workdir=work,
        )
    assert "--network=none" in cmd
    assert "--read-only" in cmd
    assert "--cap-drop=ALL" in cmd
    assert "--security-opt=no-new-privileges" in cmd
    assert any(arg.startswith("--user=") for arg in cmd)
    assert f"{scripts.resolve()}:{scripts.resolve()}:ro" in cmd
    assert f"{work.resolve()}:{work.resolve()}:rw" in cmd
    assert not any(".env" in arg or "wesmartflow.db" in arg for arg in cmd)


def test_require_os_sandbox_blocks_process_mode_when_enforced():
    with patch.dict(
        "os.environ",
        {"EXPLAINER_REQUIRE_OS_SANDBOX": "true", "EXPLAINER_SANDBOX_MODE": "process"},
    ):
        with pytest.raises(VideoError, match="强沙箱"):
            sandbox.require_os_sandbox_for_user()


def test_tenant_binding_switches_llm_billing_and_tightens_user_budget():
    assert tenant.llm_billing_kwargs() == {
        "user_id": tenant.SYSTEM_USER_ID,
        "with_quota": False,
        "is_system": True,
    }
    with tenant.bind_user("user-42"):
        assert tenant.llm_billing_kwargs() == {
            "user_id": "user-42",
            "with_quota": True,
            "is_system": False,
        }
    assert tenant.current_user_id() == tenant.SYSTEM_USER_ID

    with (
        patch.dict("os.environ", {"EXPLAINER_USER_MAX_CREDITS": "3000000"}),
        patch(
            "services.credit_quota.assert_available", return_value=None
        ) as check_mock,
        patch("services.credit_quota.budget_credits", return_value=2_000_000),
    ):
        caps = tenant.enforce_user_preflight("user-42", {"max_credits": 10_000_000})
    check_mock.assert_called_once_with("user-42", "llm")
    assert caps["max_credits"] == 2_000_000


def test_workflow_blocks_unsafe_topic_and_story_for_end_user(tmp_path):
    unsafe = SimpleNamespace(
        is_safe=False, reason="命中违规规则", category="illegal", layer=1
    )
    safe = SimpleNamespace(is_safe=True, reason="", category="", layer=0)
    fake_guard = MagicMock()
    fake_guard.check_input = AsyncMock(return_value=unsafe)
    fake_guard.log_violation = MagicMock()

    with patch("services.content_guard.get_content_guard", return_value=fake_guard):
        with pytest.raises(VideoError, match="视频主题未通过内容安全审核"):
            asyncio.run(
                workflow.run(
                    tmp_path / "run-bad-topic",
                    "违规主题示例",
                    user_id="user-42",
                    until="contract",
                )
            )
    fake_guard.log_violation.assert_called_once()

    # 主题安全但生成字幕违规时，在 contract 阶段产出后拦截
    fake_guard2 = MagicMock()
    fake_guard2.check_input = AsyncMock(side_effect=[safe, unsafe])
    fake_guard2.log_violation = MagicMock()

    async def fake_contract(folder, topic, **_kw):
        ed = folder / "editorial"
        ed.mkdir(parents=True, exist_ok=True)
        story = {
            "title": "测试标题",
            "shots": [{"id": "s1", "captions": [{"zh": "违规字幕", "en": "bad"}]}],
        }
        (ed / "editorial-session.json").write_text(
            json.dumps({"story": story, "budget": {}}), encoding="utf-8"
        )
        return {"status": "story_ready_for_visual_development", "story": story}

    with (
        patch("services.content_guard.get_content_guard", return_value=fake_guard2),
        patch("services.credit_quota.assert_available", return_value=None),
        patch("services.credit_quota.budget_credits", return_value=4_000_000),
    ):
        with pytest.raises(VideoError, match="生成的视频剧本与字幕未通过内容安全审核"):
            asyncio.run(
                workflow.run(
                    tmp_path / "run-bad-story",
                    "正常科学主题",
                    user_id="user-42",
                    until="contract",
                    runners={"contract": fake_contract},
                )
            )
