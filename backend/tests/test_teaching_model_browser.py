"""A pre-story authored computation reaches real Canvas unchanged."""

import pytest
from services.explainer_video import VideoError
from services.explainer_video.lab.director.stages import teaching_model
from services.explainer_video.lab.director.stages.editorial import EditorialSession
from services.explainer_video.lab.director.stages.session import DirectorSession
from services.explainer_video.lab.director.render.canvas import capture
from test_editorial_agent import seed, story
from test_teaching_model import model
from test_calculation_browser import SOURCE


def test_teaching_model_is_used_by_browser_and_stale_drawing_override_cannot_replace_it(
    tmp_path,
):
    ed = EditorialSession(tmp_path / "editorial", "Topic")
    seed(ed)
    teaching_model.set_model(ed, model())
    data = story()
    for shot in data["shots"]:
        shot["teaching_refs"] = {
            "quantities": ["output"],
            "conditions": ["linear-range"],
            "calculation": "response",
        }
    ed.set_story(data)
    director = DirectorSession(tmp_path / "visual")
    director.state["story"] = ed.state["story"]
    actual = director.effective_story()["shots"][0]
    actual.update(id="lesson", duration=4, captions=[], subject_required=False)
    preview = capture(tmp_path / "render", actual, SOURCE)
    for frame in preview["worker"]["states"]:
        assert frame["model_bindings"]["value"]["value"] == 2 * frame["seconds"]
        assert frame["calculation_model"] == "process"
    sid = data["shots"][0]["id"]
    director.state["calculation_contracts"] = {sid: {"source": "different function"}}
    with pytest.raises(VideoError, match="upstream"):
        director.effective_story()
