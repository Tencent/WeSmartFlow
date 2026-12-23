"""按段推进：一次只跑一段，到段尾就停，产物落盘（管理员 11-11）。"""

import asyncio
import json

import pytest

from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages import segments
from services.explainer_video.lab.director.stages.editorial import (
    EditorialSession,
    registry,
    research_gate,
)
from test_editorial_agent import seed

RESEARCH_TOOLS = {"search_sources", "read_source", "record_fact", "inspect_editorial"}
WRITING_TOOLS = {"set_brief", "write_story", "patch_story", "submit_story"}


def test_the_default_runs_the_whole_pipeline(monkeypatch):
    monkeypatch.delenv(segments.ENV, raising=False)
    assert segments.stop_at() == "cut"
    assert segments.ends_here("research") is False
    assert segments.allowed("canvas") is True


def test_both_segment_names_and_product_names_are_understood():
    assert segments.stop_at("facts") == "research"
    assert segments.stop_at("beats") == "contract"
    assert segments.stop_at("整片") == "cut"
    assert segments.ends_here("research", "research") is True
    assert segments.allowed("contract", "research") is False


def test_an_unknown_segment_is_refused_rather_than_silently_running_everything():
    with pytest.raises(VideoError, match="unknown segment"):
        segments.stop_at("reaserch")


def test_the_research_segment_only_has_the_research_tools(tmp_path):
    """跑到研究段为止时，写 brief / 写稿的工具根本不存在——不是靠提示词劝它别写。"""
    session = EditorialSession(tmp_path, "A question")
    tools = registry(session, None, until="research")
    for name in RESEARCH_TOOLS | {"finish_research"}:
        assert name in tools, name
    for name in WRITING_TOOLS:
        assert name not in tools, name


def test_the_contract_segment_has_the_writing_tools_and_no_finish_research(tmp_path):
    session = EditorialSession(tmp_path, "A question")
    tools = registry(session, None, until="contract")
    for name in RESEARCH_TOOLS | WRITING_TOOLS:
        assert name in tools, name
    assert "finish_research" not in tools


def test_the_gate_names_what_is_still_missing(tmp_path):
    session = EditorialSession(tmp_path, "A question")
    report = research_gate(session)
    assert report["ok"] is False
    failed = {row["item"]: row["detail"] for row in report["checks"] if not row["pass"]}
    assert failed, "空会话要有明确的缺口"
    assert any("证据够用" in item for item in failed)
    # 空的目录里没有卡，所以"引文"一类不是失败项——缺口要说的是"还没有证据"，不是"引文错了"
    assert len(report["checks"]) == 4
    assert report["spot_check"] == []


def test_a_complete_research_folder_passes_the_gate(tmp_path):
    session = EditorialSession(tmp_path, "A question")
    seed(session)
    report = research_gate(session)
    assert report["ok"] is True, [row for row in report["checks"] if not row["pass"]]
    assert report["facts"] == 4
    assert report["stats"]["sources_cited"] == 3
    assert report["stats"]["publishers"] >= 2
    # 抽样按出版方轮取：nasa 的两条只取两条以内的额度，不会全是同一个网站
    assert 3 <= len(report["spot_check"]) <= 5
    assert all(row["quote"] for row in report["spot_check"])


def test_the_gate_rechecks_quotes_instead_of_trusting_the_earlier_write(tmp_path):
    """来源正文被换掉之后，原来"逐字命中"的引文就不成立了。"""
    session = EditorialSession(tmp_path, "A question")
    seed(session)
    for source in session.state["sources"].values():
        source["text"] = (
            "Unrelated text about something else entirely, no overlap at all."
        )
    report = research_gate(session)
    assert report["ok"] is False
    detail = " ".join(row["detail"] for row in report["checks"])
    assert "引文在" in detail


def test_finish_research_writes_the_report_and_stops_the_segment(tmp_path):
    session = EditorialSession(tmp_path, "A question")
    seed(session)
    tool = registry(session, None, until="research").get("finish_research")
    result = asyncio.run(tool.fn())

    assert result["stopped"] is True and result["status"] == "research_ready"
    assert session.state["status"] == "research_ready"
    saved = json.loads((tmp_path / "research-report.json").read_text())
    assert saved["ok"] is True and saved["segment"] == "research"
    assert saved["facts"] == 4

    # 同一段再跑一次不会重新开一场对话（钱已经花过了）
    again = asyncio.run(
        __import__(
            "services.explainer_video.lab.director.stages.editorial",
            fromlist=["run"],
        ).run(tmp_path, "A question", until="research")
    )
    assert again == "research_ready"


def test_finish_research_refuses_and_says_what_to_fix(tmp_path):
    session = EditorialSession(tmp_path, "A question")
    seed(session)
    for source in session.state["sources"].values():
        source["text"] = (
            "Unrelated text about something else entirely, no overlap at all."
        )
    tool = registry(session, None, until="research").get("finish_research")
    with pytest.raises(VideoError, match="研究段还不能收尾"):
        asyncio.run(tool.fn())
    assert session.state["status"] != "research_ready"
    saved = json.loads((tmp_path / "research-report.json").read_text())
    assert saved["ok"] is False


def test_known_sites_are_routed_to_their_machine_endpoints():
    """Wikipedia / StackExchange 的网页拒绝通用 HTTP 客户端，正文却是公开的：走机器接口。"""
    from services.explainer_video.lab.director.robust.webtext import (
        stackexchange_api,
        wikipedia_api,
    )

    assert "action=query" in wikipedia_api(
        "https://en.wikipedia.org/wiki/NP_(complexity)"
    )
    # 搜索给的是百分号编码的地址，取标题时不能二次编码
    api = wikipedia_api("https://en.wikipedia.org/wiki/Cook%E2%80%93Levin_theorem")
    assert "%25" not in api and "Cook" in api
    assert wikipedia_api("https://news.mit.edu/2009/explainer-pnp") is None

    assert stackexchange_api(
        "https://math.stackexchange.com/questions/836837/confused-with-the-definition-of-np"
    ) == (
        "https://api.stackexchange.com/2.3/questions/836837?site=math&filter=withbody"
    )
    assert stackexchange_api("https://example.com/questions/1") is None


def test_a_finished_segment_stays_valid_after_the_code_changes(tmp_path):
    """一段跑完、代码又改了：这一段仍是下一段的输入，不该判 inputs changed。"""
    session = EditorialSession(tmp_path, "A question")
    seed(session)
    session.state["status"] = "research_ready"
    session.state["identity"] = "older-code"
    session.persist()

    again = EditorialSession(tmp_path, "A question")
    assert again.accepted_under_identity == "older-code"
    assert again.state["status"] == "research_ready"


def test_the_old_evidence_is_rechecked_before_the_next_segment_starts(tmp_path):
    """换段之后按现在的规则再核一遍：引文对不上就先回研究段，不能带进合同段。"""
    from services.explainer_video.lab.director.stages.editorial import run

    session = EditorialSession(tmp_path, "A question")
    seed(session)
    session.state["status"] = "research_ready"
    session.state["identity"] = "older-code"
    for source in session.state["sources"].values():
        source["text"] = (
            "Unrelated text about something else entirely, no overlap at all."
        )
    session.persist()

    with pytest.raises(VideoError, match="不再成立"):
        asyncio.run(run(tmp_path, "A question", until="contract"))
    # 复核结论落盘，回到研究段能看到缺什么
    saved = json.loads((tmp_path / "research-report.json").read_text())
    assert saved["ok"] is False
