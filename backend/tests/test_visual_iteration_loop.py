"""Iteration capability, observation, stop, resume and candidate regression checks."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch
import pytest
from PIL import Image
from services.daily_courses import agent_videos
from services.explainer_video import VideoError
from services.explainer_video.lab.director.perceive import frames
from services.explainer_video.lab.director.robust import models
from services.explainer_video.lab.director.stages import parallel
from services.explainer_video.lab.director.stages.tools import convergence, review
from services.explainer_video.lab.director.stages.visual import VisualSession


def test_drawing_defaults_to_vision_flash_without_changing_editorial(monkeypatch):
    monkeypatch.setenv("EXPLAINER_AGENT_MODEL", "deepseek-v4-pro-202606")
    monkeypatch.delenv("EXPLAINER_SHOT_MODEL", raising=False)
    monkeypatch.delenv("EXPLAINER_SHOT_SEES_FRAMES", raising=False)
    assert models.agent_model() == "deepseek-v4-pro-202606"
    assert models.shot_model() == "deepseek-v4-flash" and models.shot_sees_frames()
    monkeypatch.setenv("EXPLAINER_SHOT_MODEL", "deepseek-v4-pro-202606")
    assert not models.shot_sees_frames()


def test_flash_uses_supported_tool_choice_only():
    assert models.compatible_tool_choice("deepseek-v4-flash", "required") == "auto"
    assert (
        models.compatible_tool_choice("deepseek-v4-pro-202606", "required")
        == "required"
    )


class Session:
    def __init__(self):
        self.state = {
            "budget": {},
            "versions": {"s1": [{"n": i} for i in range(15)]},
            "ladder": {"s1": {"review_streak": {"review:science": 2}, "streak": {}}},
            "shot_reviews": {"s1": {"pass": False}},
            "handoff": {"s1": {"shot_id": "s1"}},
        }
        self.director = SimpleNamespace(
            state={"previews": {"s1": {"identity": "old"}}},
            shot=lambda sid: {"duration": 20},
        )

    def persist(self):
        pass

    def log(self, *args, **kwargs):
        pass

    def add_feedback(self, *a, **kw):
        return VisualSession.add_feedback(self, *a, **kw)


def test_real_admin_reopen_gets_a_fresh_repair_cycle(tmp_path, monkeypatch):
    session = Session()
    monkeypatch.setattr(agent_videos, "_session", lambda folder: session)
    agent_videos.reopen_handoff(tmp_path, "v1", "s1", "仅修复请求穿过边界的路径")
    assert convergence.churn_reason(session.state, "s1") is None
    assert len(session.state["versions"]["s1"]) == 15
    assert session.state["repair_cycles"]["s1"]["version_base"] == 15
    session.state["versions"]["s1"] += [{"n": i} for i in range(15, 30)]
    assert convergence.churn_reason(session.state, "s1") == "version_cap"


def test_handoff_route_reuses_long_server_suggestions(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers import admin_daily_courses as routes

    session = Session()
    suggestion = ["主图需要扩大。" * 150, "保留公式和说明文字。"]
    session.state["handoff"]["s1"]["suggestion"] = suggestion
    session.state["handoff"]["s2"] = {"shot_id": "s2"}
    video_id = "a" * 32
    path = tmp_path / video_id / "agent" / "visual"
    path.mkdir(parents=True)
    (path / "visual-session.json").touch()
    video = {"id": video_id, "status": "running"}
    monkeypatch.setattr(routes, "_require", lambda _: {"id": "course"})
    monkeypatch.setattr(routes, "_admin_course", lambda _: {"video": video})
    monkeypatch.setattr(routes.videos, "root", lambda: tmp_path)
    monkeypatch.setattr(routes.videos, "get", lambda _: video)
    monkeypatch.setattr(
        routes.videos, "update", lambda *args, expect, **fields: video.update(fields)
    )
    monkeypatch.setattr(agent_videos, "_session", lambda _: session)
    app = FastAPI()
    app.include_router(routes.router)
    app.dependency_overrides[routes.require_admin] = lambda: "admin"
    client = TestClient(app)
    url = "/api/admin/daily-courses/course/video/handoff"
    body = {"video_id": video_id, "shot_id": "s1", "action": "revise"}

    assert client.post(url, json={**body, "use_suggestions": True}).status_code == 409
    assert "s1" in session.state["handoff"]
    video["status"] = "needs_admin"
    assert (
        client.post(url, json={**body, "note": "".join(suggestion)}).status_code == 422
    )
    assert (
        client.post(
            url, json={**body, "action": "accept", "use_suggestions": True}
        ).status_code
        == 422
    )
    result = client.post(
        url, json={**body, "note": "保留原有推导", "use_suggestions": True}
    )
    assert result.status_code == 200, result.text
    assert set(session.state["handoff"]) == {"s2"}
    assert "保留原有推导" in session.state["admin_feedback"][0]["note"]
    assert "\n".join(suggestion) in session.state["admin_feedback"][0]["note"]

    def unavailable(_):
        raise VideoError("恢复检查点不可用")

    monkeypatch.setattr(routes.videos, "resume", unavailable)
    result = client.post(
        url, json={**body, "shot_id": "s2", "note": "请检查文字对比度"}
    )
    assert result.status_code == 200
    assert not session.state["handoff"]
    assert "镜头处理已保存" in result.json()["video"]["error"]
    assert "恢复检查点不可用" in result.json()["video"]["error"]


def test_partial_handoff_is_not_runnable():
    state = {
        "handoff": {"s1": {"shot_id": "s1"}},
        "shot_reviews": {"s1": {"pass": False}},
    }
    assert convergence.runnable_shots(["s1", "s2"], state) == ["s2"]
    assert not parallel.should_stop_for_handoff(["s1", "s2"], state)


def test_new_science_finding_does_not_count_as_old_failure():
    state = {}
    convergence.observe_findings(
        state, "s1", "v1", [{"rule": "science", "evidence": "桶内令牌数量和读数不一致"}]
    )
    convergence.observe_findings(
        state,
        "s1",
        "v2",
        [{"rule": "science", "evidence": "图中显存单位被错误地标注成秒"}],
    )
    assert convergence.churn_reason(state, "s1") is None
    convergence.observe_findings(
        state,
        "s1",
        "v3",
        [{"rule": "science", "evidence": "图中显存单位被错误地标注成秒"}],
    )
    assert convergence.churn_reason(state, "s1") is None
    for n in (4, 5):
        convergence.observe_findings(
            state,
            "s1",
            f"v{n}",
            [{"rule": "science", "evidence": "图中显存单位被错误地标注成秒"}],
        )
    assert convergence.churn_reason(state, "s1") == "same_review_rule"


def test_previous_and_current_images_reach_author(tmp_path):
    a, b = tmp_path / "a.jpg", tmp_path / "b.jpg"
    Image.new("RGB", (40, 40), "red").save(a)
    Image.new("RGB", (40, 40), "blue").save(b)
    session = Session()
    session.director.state["previews"] = {"s1": {"identity": "v1", "contact": str(a)}}

    class Memory:
        def __init__(self):
            self.messages = []

        def all_messages(self):
            return self.messages

        def append(self, row):
            self.messages.append(row)

    memory = Memory()
    frames.show_frames(memory, "s1", session)
    session.director.state["previews"]["s1"] = {"identity": "v2", "contact": str(b)}
    frames.show_frames(memory, "s1", session)
    paths = [
        x["image_url"]["url"]
        for x in memory.messages[-1]["content"]
        if x.get("type") == "image_url"
    ]
    assert paths == ["file://" + str(a), "file://" + str(b)]
    text = memory.messages[-1]["content"][0]["text"]
    assert "v1" in text and "v2" in text
    encoded = frames.attach_frames(memory.messages)
    assert sum(x.get("type") == "image_url" for x in encoded[-1]["content"]) == 2
    assert isinstance(encoded[0]["content"], str)


def test_fallback_restores_the_recorded_candidate(tmp_path):
    old = tmp_path / "good"
    old.mkdir()
    (old / "component.js").write_text("old-source")
    state = {
        "shot_review_history": {},
        "shot_reviews": {},
        "admin_attention": [],
        "versions": {
            "s1": [
                {
                    "n": 1,
                    "identity": "good",
                    "technical_pass": True,
                    "directory": str(old),
                },
                {
                    "n": 2,
                    "identity": "bad",
                    "technical_pass": False,
                    "directory": str(tmp_path / "bad"),
                },
            ]
        },
    }
    director = SimpleNamespace(
        state={"components": {"s1": {"source": "new-source"}}, "reviews": {}}
    )
    director.shot = lambda sid: {}
    director.feedback_key = lambda sid: "feedback"
    director.persist = lambda: None

    def write(sid, source):
        director.state["components"][sid] = {"source": source}
        return "good"

    director.write_component = write
    session = SimpleNamespace(
        state=state,
        director=director,
        folder=tmp_path,
        persist=lambda: None,
        note_version_verdict=lambda *a: None,
    )
    current = {"identity": "bad", "technical_pass": False}
    session.current_preview = lambda sid: current

    async def preview(sid):
        current.update(identity="good", technical_pass=True)

    c = SimpleNamespace(
        session=session, director=director, llm=None, calibrate_fn=None, preview=preview
    )
    with patch.object(review, "identity", return_value="good"):
        accepted = asyncio.run(review.build(c)["keep_least_bad_shot"]("s1"))
    assert accepted["accepted_version"] == 1
    assert (
        current["identity"] == "good"
        and director.state["components"]["s1"]["source"] == "old-source"
    )
    assert state["shot_reviews"]["s1"]["unreviewed_candidate"]
    assert state["shot_reviews"]["s1"]["pass"] is False and "s1" in state["handoff"]


def test_released_export_refuses_generation_lock(tmp_path, monkeypatch):
    visual = agent_videos.folder(tmp_path, "v1") / "visual"
    visual.mkdir(parents=True)
    (visual / "director-session.json").write_text("{}")
    called = []
    from services.explainer_video.lab.director.stages import export

    monkeypatch.setattr(export, "export", lambda *a, **k: called.append("render"))
    with parallel.RunLock(visual):
        with pytest.raises(VideoError, match="已经有进程在跑"):
            agent_videos.export_released(tmp_path, "v1")
    assert called == []


def test_iteration_boundary_stops_before_another_model_request(tmp_path):
    from agent_core.agent.loop import tool_calling_loop
    from agent_core.agent.events import AgentFinalEvent
    from agent_core.llm.base import LLMResponse, StreamFinishEvent, ToolCallRequest
    from agent_core.runtime import new_context
    from agent_core.runtime.budget import CancelledByCaller
    from agent_core.memory import FullMemory
    from agent_core.tool.registry import ToolRegistry
    from services.explainer_video.lab.director.stages.editorial import EditorialTool
    from services.explainer_video.lab.director.stages.visual import VisualLLM

    session = Session()
    session.state = {
        "budget": {},
        "versions": {},
        "shot_reviews": {},
        "model_calls": 0,
        "usage": [],
        "tool_calls": 0,
    }
    session.failed_response = None
    session.folder = tmp_path
    session.lock = asyncio.Lock()
    ctx = new_context(scope="iteration-test")

    class Author:
        model_name = "deepseek-v4-flash"
        calls = 0

        async def stream_think(self, messages, **kwargs):
            self.calls += 1
            assert kwargs["tool_choice"] == "auto"
            yield StreamFinishEvent(
                LLMResponse(
                    content="",
                    finish_reason="tool_calls",
                    tool_calls=[ToolCallRequest(str(self.calls), "review_probe", {})],
                    usage={"total_tokens": 1},
                )
            )

    author = Author()
    llm = VisualLLM(author, session, ctx)
    llm.tool_choice = lambda: "required"

    def check():
        if convergence.checkpoint_shot(session, "s1", ctx.budget):
            raise CancelledByCaller("s1 stopped")

    llm.before_stream = check

    def failed_review():
        convergence.observe_findings(
            session.state,
            "s1",
            f"v{author.calls}",
            [
                {
                    "finding_id": "count-mismatch",
                    "rule": "science",
                    "evidence": "count mismatch",
                }
            ],
        )
        return {"pass": False}

    tools = ToolRegistry()
    tools.register(
        EditorialTool("review_probe", "probe", {}, [], failed_review, session)
    )

    async def system(_):
        return "Use the review tool."

    async def save(*_):
        check()

    async def go():
        return [
            e
            async for e in tool_calling_loop(
                llm=llm,
                tools=tools,
                ctx=ctx,
                memory=FullMemory(),
                system_prompt=system,
                on_tool_result=save,
            )
        ]

    events = asyncio.run(go())
    assert author.calls == 4  # local, diagnosis, restructure, then deterministic stop
    assert session.state["handoff"]["s1"]["stop_reason"] == "same_review_rule"
    assert (
        isinstance(events[-1], AgentFinalEvent)
        and events[-1].finish_reason.value == "cancelled"
    )


def test_inventory_state_uses_completed_events_and_one_admission_decision():
    import subprocess

    host = (
        __import__("pathlib").Path(models.__file__).parents[1] / "render/canvas_host.js"
    )
    code = host.read_text()
    start = code.index(" function inventoryState(")
    end = code.index("\n // Inventory state helper end", start)
    javascript = (
        code[start:end]
        + """\nconst opts={initial:1,capacity:3,refills:[{at:1,duration:1,amount:1},{at:2,duration:1,amount:1}],requests:[{id:"request",at:0,cost:3,policy:"queue"}]};
const a=inventoryState(1.5,opts),b=inventoryState(2.5,opts),c=inventoryState(3,opts);
if(a.available!==1||a.inFlight.length!==1||a.requests[0].status!=="waiting")throw Error(JSON.stringify(a));
if(b.available!==2||b.requests[0].status!=="waiting")throw Error(JSON.stringify(b));
if(c.available!==0||c.requests[0].status!=="admitted"||c.requests[0].admittedAt!==3)throw Error(JSON.stringify(c));
const d=inventoryState(3,{...opts,requests:[{id:"reject",at:0,cost:3,policy:"reject"}]});
if(d.requests[0].status!=="rejected"||d.available!==3)throw Error(JSON.stringify(d));
const full=inventoryState(4,{initial:2,capacity:3,refills:[{at:1,amount:4}]});if(full.available!==3||full.overflow!==3)throw Error(JSON.stringify(full));
let rejected=false;try{inventoryState(1,{initial:0,capacity:3,refills:[{at:0,amount:-1}]})}catch(e){rejected=true}if(!rejected)throw Error("invalid input accepted");
console.log("stock, flight, capacity, admission and rejection agree");"""
    )
    result = subprocess.run(["node", "-e", javascript], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_exhausted_caption_edit_routes_once_and_stops_the_worker():
    session = Session()
    session.state = {"tool_calls": 0, "versions": {}, "shot_reviews": {}}

    def unavailable(**kwargs):
        raise VideoError(
            "s1 already had 2 subtitle corrections; stop and report what is still wrong"
        )

    base = SimpleNamespace(
        name="correct_captions",
        description="fix",
        parameters={
            "properties": {"shot_id": {"type": "string"}},
            "required": ["shot_id"],
        },
        fn=unavailable,
    )
    tool = parallel.ShotTool(base, session, "s1")

    async def run():
        first = [json.loads(x) async for x in tool.async_stream_run()]
        second = [json.loads(x) async for x in tool.async_stream_run()]
        return first[-1], second[-1]

    first, second = asyncio.run(run())
    assert first["ok"] is False and second["stop"]
    assert session.state["handoff"]["s1"]["owner"] == "contract"
    assert session.state["tool_calls"] == 1


def test_inventory_state_runs_in_the_real_renderer(tmp_path):
    from services.explainer_video.lab.director.render.canvas import capture

    source = """const KEY_FRAMES = [[1.5,"waiting"],[2.5,"refill"],[3.5,"admitted"]];
function draw(ctx,t,d,A){
 A.backdrop(ctx,{grain:false});
 const m=A.inventoryState(t,{initial:1,capacity:3,
  refills:[{at:1,duration:1,amount:1},{at:2,duration:1,amount:1}],
  requests:[{id:"q",at:0,cost:3,policy:"queue"}]});
 A.subject(ctx,"inventory",()=>{
  for(let i=0;i<m.available;i++)A.dot(ctx,240+i*100,350,35,"blue");
  A.text(ctx,"库存 "+m.available,700,300,30,A.C.ink,"left");
 });
 return {available:m.available,inFlight:m.inFlight.length,status:m.requests[0].status};
}"""
    shot = {
        "id": "stock",
        "duration": 4,
        "theme": "light",
        "captions": [
            {"start": 0, "end": 4, "zh": "库存示意。", "en": "Illustrative stock."}
        ],
    }
    result = capture(tmp_path, shot, source)
    states = [s["state"] for s in result["worker"]["states"]]
    assert not result["worker"]["errors"]
    assert [(s["available"], s["status"]) for s in states] == [
        (1, "waiting"),
        (2, "waiting"),
        (0, "admitted"),
    ]
