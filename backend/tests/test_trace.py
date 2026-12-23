"""trace.py turns a run folder into a nested, costed page without touching agent state."""

import json

from services.explainer_video.lab.director import trace


def _w(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False))


def test_trace_nests_calls_under_shots_and_versions_and_sums_cost(tmp_path):
    run = tmp_path / "run"

    def usage(c):
        return {
            "prompt_tokens": 1000,
            "cached_tokens": 400,
            "completion_tokens": 50,
            "cost_usd": c,
        }

    _w(
        run / "development-result.json",
        {"topic": "T", "status": "film_ready_for_human_review"},
    )
    _w(
        run / "editorial" / "editorial-input-1000000000000000001.json",
        {"messages": [{"role": "system", "content": "x"}], "tools": []},
    )
    _w(
        run / "editorial" / "editorial-response-1000000000000000001.json",
        {
            "content": "",
            "tool_calls": [
                {"id": "c1", "function": {"name": "search_sources", "arguments": "{}"}}
            ],
            "usage": usage(0.01),
        },
    )
    tools = [
        {
            "function": {
                "name": "render_preview",
                "description": "[Only for shot s1] render",
            }
        }
    ]
    _w(
        run / "visual" / "visual-input-1000000000000000002.json",
        {"messages": [{"role": "system", "content": "w"}], "tools": tools},
    )
    _w(
        run / "visual" / "visual-response-1000000000000000002.json",
        {
            "content": "",
            "tool_calls": [
                {
                    "id": "c2",
                    "function": {
                        "name": "render_preview",
                        "arguments": '{"shot_id": "s1"}',
                    },
                }
            ],
            "usage": usage(0.02),
            "metadata": {"model": "pro", "call_copies": 2},
        },
    )
    _w(
        run / "visual" / "film-shot-s1-history.json",
        [{"role": "tool", "tool_call_id": "c2", "content": '{"ok": true}'}],
    )
    shot = run / "visual" / "shots" / "s1" / "abc"
    _w(
        shot / "preview.json",
        {
            "shot_id": "s1",
            "identity": "abc",
            "technical_pass": False,
            "layout_issues": [{"kind": "text_collision", "evidence": "A and B overlap"}]
            * 3,
        },
    )
    _w(
        run / "visual" / "visual-eyes-input-1000000000000000003.json",
        {"shot_id": "s1", "identity": "abc", "prompt": "look", "images": []},
    )
    _w(
        run / "visual" / "visual-eyes-response-1000000000000000003.json",
        {"shot_id": "s1", "content": "右侧空着", "usage": usage(0.001)},
    )
    (run / "visual" / "decisions.jsonl").write_text(
        json.dumps(
            {
                "at": 1000000000.5,
                "plugin": "checks",
                "shot_id": "s1",
                "identity": "abc",
                "decision": "fail",
                "kinds": ["text_collision"],
                "render_seconds": 4.2,
            }
        )
        + "\n"
    )
    data = trace.build(run)
    assert (
        data["total"]["calls"] == 3
        and abs(data["total"]["cost"] - 0.031) < 1e-9
        and data["total"]["hedged"] == 1
    )
    assert data["shots"]["s1"]["calls"] == 2 and data["shots"]["s1"]["renders"] == 1
    page = (run / "trace.html").read_text()
    # one issue repeated on 3 frames is one place (v4 audit L4), not "×3"
    assert (
        "镜头 s1" in page
        and "text_collision×1" in page
        and "1 处（3 次）" in page
        and "看图助手" in page
        and "研究" in page
        and "对冲" in page
        and "程序检查" in page
        and "渲染 4s" in page
    )
    assert (
        "总览" in page
        and "渲染/不过/崩溃" in page
        and data["waste"]["failed_renders"] == 1
    )


def test_plugin_registry_owns_every_identity_file_and_every_module():
    from services.explainer_video.lab.director import plugins

    for identity in ("editorial", "visual", "render"):
        files = plugins.identity_files(identity)
        assert files and all(p.exists() for p in files.values()), identity
        assert plugins.identity_digest(identity)
    root = plugins.ROOT
    modules = {
        str(p.relative_to(root))[:-3].replace("/", ".")
        for p in root.rglob("*.py")
        if p.name not in ("__init__.py", "plugins.py", "paths.py")
        and "legacy" not in p.parts
        and "__pycache__" not in p.parts
    }
    declared = {p.name for p in plugins.REGISTRY}
    assert len(declared) == len(plugins.REGISTRY), "plugin names must be unique"
    assert modules <= declared, sorted(modules - declared)
