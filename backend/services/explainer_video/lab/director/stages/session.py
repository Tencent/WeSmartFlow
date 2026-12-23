"""Production contracts and approvals; structure never certifies teaching or taste."""

import copy
import json
import math
import re
from pathlib import Path

from .... import VideoError
from ....common import _save, digest
from ..render.canvas import identity
from ..reviews.policy import POLICY_KEY, validate_review

# 字幕读速（每秒）：这些都是唯一口径，提示词、复查提示与拦截都用它，不要再各写一套。
# ZH_TARGET / EN_TARGET 是写进提示词的目标，作者照着这个写；READ_SLACK 给一点余量，程序按目标 × 余量拦截，
# 免得为一两个字拒稿（kakeya 11-05：27 字塞 28 字，同一条补丁发了六次，运行停死）。
ZH_TARGET, EN_TARGET = 4.5, 2.6
READ_SLACK = 1.1


def _text(value, name):
    if not isinstance(value, str) or not value.strip():
        raise VideoError(f"{name} is missing or empty; it must be a non-empty string")


def _number(value):
    return (
        not isinstance(value, bool)
        and isinstance(value, (int, float))
        and math.isfinite(value)
    )


def reading_units(text):
    """How long a Chinese subtitle takes to read: each Chinese character or punctuation mark is 1;
    a run of digits/Latin letters (2.500000001, Kakeya) is read as one item, about 1 unit per 3 characters."""
    units = 0.0
    for token in re.findall(r"[0-9A-Za-z.,%+\-−×=^_/]+|\S", str(text or "")):
        units += (
            math.ceil(len(token) / 3)
            if re.match(r"[0-9A-Za-z]", token) and len(token) > 1
            else 1
        )
    return units


BEAT_SEP = re.compile(r"[；;]")
WINDOW = re.compile(r"^\s*(\d+(?:\.\d+)?)\s*[–\-~～]\s*(\d+(?:\.\d+)?)\s*s\s*[：:]\s*")


def beat_label(beat):
    # The legacy flattened contract uses semicolons as record separators.
    # Normalize punctuation only in that derived view; preserve authored beats.
    see = BEAT_SEP.sub("，", (beat.get("invariant") or beat["see"]).strip())
    return f"{beat['start']:g}–{beat['end']:g}s：{see}"


def contract_view(shot):
    """A shot's picture contract read from its beats (11-10, admin: a shot is several pictures over time, not one).

    Stories that write `beats` get start_image / end_image / must_see derived from them, so the three can no longer
    describe different pictures (daily course s4: start_image "a tall bar beside a short bar", must_see "the tall bar
    collapses into a short bar" — seven reviews alternated between the two). Each derived must_see item carries its
    window ("3–7s：…"), and the reviewer judges it on that window only. Shots without beats are returned unchanged, so
    films made before this keep their render identities.
    """
    beats = shot.get("beats")
    if (
        not isinstance(beats, list)
        or not beats
        or not all(isinstance(b, dict) and b.get("see") for b in beats)
    ):
        return shot
    view = dict(shot)
    if any("invariant" in beat for beat in beats) and not all(
        isinstance(beat.get("invariant"), str) and beat["invariant"].strip()
        for beat in beats
    ):
        raise VideoError(
            "every beat needs a non-empty invariant when using an explicit teaching contract"
        )
    view["start_image"] = (beats[0].get("invariant") or beats[0]["see"]).strip()
    view["end_image"] = (beats[-1].get("invariant") or beats[-1]["see"]).strip()
    view["must_see"] = "；".join(beat_label(b) for b in beats)
    return view


def must_see_windows(must_see):
    """[(start, end) or None] for each must_see item, from a "a–bs：" prefix (written by contract_view)."""
    out = []
    for item in BEAT_SEP.split(must_see or ""):
        if not item.strip():
            continue
        m = WINDOW.match(item)
        out.append((float(m.group(1)), float(m.group(2))) if m else None)
    return out


def beat_issues(sid, beats, duration):
    """这一镜的节拍有哪几处不合格（`validate_beats` 抛其中第一条）。

    分成"全部列出"和"抛第一条"两件事，是因为作者一次只看到一条时会一条一条试：
    11-12 三场合同段里，首稿的结构往返 15 次，全是节拍分号、结束时间对齐、条数这类可以一次说完的事。
    """
    if not isinstance(beats, list) or not 2 <= len(beats) <= 5:
        return [
            f"{sid}: beats has {len(beats) if isinstance(beats, list) else 0} entries; give 2–5 beats "
            "[{start, end, see}] that cover the shot from 0 to its duration, one picture state each"
        ]
    issues = []
    explicit = any(isinstance(beat, dict) and "invariant" in beat for beat in beats)
    last = 0
    for i, beat in enumerate(beats):
        if not isinstance(beat, dict):
            issues.append(f"{sid}: beats[{i}] must be an object {{start, end, see}}")
            return issues
        start, end, see = beat.get("start"), beat.get("end"), beat.get("see")
        if not _number(start) or not _number(end) or not start < end:
            issues.append(
                f"{sid}: beats[{i}] has start {start!r}, end {end!r}; need numbers with start < end"
            )
            continue
        if abs(start - last) > 0.05:
            issues.append(
                f"{sid}: beats[{i}] starts at {start:g}s but the previous beat ended at {last:g}s; "
                "beats are consecutive with no gap or overlap (the first starts at 0)"
            )
        if not isinstance(see, str) or not see.strip():
            issues.append(
                f"{sid}: beats[{i}].see is missing or empty; it must be a non-empty string"
            )
        if explicit and (
            not isinstance(beat.get("invariant"), str) or not beat["invariant"].strip()
        ):
            issues.append(
                f"{sid}: beats[{i}].invariant is missing; every beat must state the observable teaching relation"
            )
        last = end
    if abs(last - duration) > 0.05:
        issues.append(
            f"{sid}: the last beat ends at {last:g}s but the shot is {duration:g}s; beats must end exactly at the shot end"
        )
    return issues


def validate_beats(sid, beats, duration):
    problems = beat_issues(sid, beats, duration)
    if problems:
        raise VideoError(problems[0])


QUOTED = re.compile(r'[『「“"]([^』」”"]{1,16})[』」”"]')


def beat_caption_notes(story):
    """Subtitles that name a beat's labelled object while a different beat is on screen (program check, no model).

    Compares only names the author put in quotes inside beats (『题目』「记忆」), never guessed synonyms: a subtitle
    starting at 8 s that says 「题目」 while the 8–11 s beat turns 『评分规则』 and 『题目』 belongs to the 4–8 s beat is
    reported (11-10 daily course s2: the knob for 题目 moved at 6 s, the subtitle said 换一套题目 at 8 s, and six reviews
    alternated between "follow the order" and "match the subtitle"). Advisory: the author and the reviewers see it.
    """
    notes = []
    for shot in (story or {}).get("shots") or []:
        beats = shot.get("beats") if isinstance(shot, dict) else None
        if not isinstance(beats, list) or not all(isinstance(b, dict) for b in beats):
            continue
        names = {}
        for i, b in enumerate(beats):
            for name in QUOTED.findall(str(b.get("see") or "")):
                names.setdefault(name.strip(), set()).add(i)
        for cap in shot.get("captions") or []:
            start, text = (
                cap.get("start") if isinstance(cap, dict) else None,
                str((cap or {}).get("zh") or ""),
            )
            if not _number(start):
                continue
            here = next(
                (
                    i
                    for i, b in enumerate(beats)
                    if _number(b.get("start"))
                    and _number(b.get("end"))
                    and b["start"] <= start + 0.3 < b["end"]
                ),
                None,
            )
            if here is None:
                continue
            said = [name for name in names if len(name) >= 2 and name in text]
            for name in said:
                where = names[name]

                def span(i):
                    return f"{beats[i]['start']:g}–{beats[i]['end']:g}s"

                if min(where) > here and beats[min(where)]["start"] - start >= 1.0:
                    # Spoken before it is drawn.
                    notes.append(
                        f"{shot.get('id')}: 字幕 {start:g}s「{text[:24]}」提到「{name}」，但它要到 {span(min(where))} 那一拍才出现；"
                        f"字幕在 {span(here)}。把字幕挪后，或让它更早出场。"
                    )
                elif len(said) == 1 and here not in where:
                    # The subtitle points at one object while this beat features another (an object named earlier may
                    # still be on screen, so this fires only when the current beat names a different labelled object).
                    featured = [
                        n for n, w in names.items() if here in w and n not in said
                    ]
                    if featured:
                        notes.append(
                            f"{shot.get('id')}: 字幕 {start:g}s「{text[:24]}」说的是「{name}」，而这时 {span(here)} 那一拍突出的是"
                            f"「{'」「'.join(featured[:3])}」；「{name}」是 {'、'.join(span(i) for i in sorted(where))} 那一拍的主角。"
                            f"把字幕挪到那一拍，或调整节拍顺序。"
                        )
    return notes


def story_shape_issues(data, limits=None, *, include_pace=True, include_film=True):
    """剧本的**全部**结构问题（`validate_story` 抛其中第一条）。

    11-12：三场合同段的首稿往返 15 次，多是"节拍含分号""最后一拍没对齐""action_timeline 只有 2 条"
    这种一次就能说完的格式问题。逐条抛的结果是作者像打地鼠——改完一条又撞下一条。这里一次列全，
    由工具层合成一条报错；内容规则（读速、片长）仍按原来的顺序排在后面。
    """
    from .production import LEGACY, hard_film_seconds

    limits = limits or LEGACY
    issues = []
    if not isinstance(data, dict):
        return [
            "story must be one JSON object (title, logline, directions, shots, ...)"
        ]
    for key in ("title", "logline", "audience_arc"):
        try:
            _text(data.get(key), key)
        except VideoError as error:
            issues.append(str(error))
    directions = data.get("directions")
    if not isinstance(directions, list) or len(directions) < 2:
        issues.append(
            f"directions has {len(directions) if isinstance(directions, list) else 0} entries; list at least 2 candidate directions"
        )
    else:
        direction_ids = [row.get("id") for row in directions if isinstance(row, dict)]
        if data.get("selected_direction") not in direction_ids:
            issues.append(
                f"selected_direction {data.get('selected_direction')!r} is not a directions[].id; use one of {direction_ids}"
            )
    try:
        _text(data.get("choice_reason"), "choice_reason")
    except VideoError as error:
        issues.append(str(error))
    goals = data.get("learning_goals")
    goal_ids = set()
    if not isinstance(goals, list) or not goals:
        issues.append(
            "learning_goals is missing; give goals as [{id, question, takeaway}] (3–6 by convention)"
        )
    else:
        for goal in goals:
            if not isinstance(goal, dict):
                issues.append(
                    "each learning_goals entry must be an object {id, question, takeaway}"
                )
                continue
            for key in ("id", "question", "takeaway"):
                try:
                    _text(goal.get(key), "learning_goal." + key)
                except VideoError as error:
                    issues.append(str(error))
            gid = goal.get("id")
            if isinstance(gid, str):
                if gid in goal_ids:
                    issues.append(
                        f"learning goal id {gid!r} is used twice; ids must be unique"
                    )
                goal_ids.add(gid)
    # Sound is composed after the pictures are final (sound/compose.py); the script's sound fields are only a hint, so
    # they are not validated here (v4 audit T6: every film lost turns on "sound_design.music must be one of …" and
    # "unsupported sound event kind: chime"). The story is NOT modified: its key must stay the one that was reviewed
    # (v5 smoke 11-05: normalising here made "the latest draft differs from the reviewed story" and blocked submit).
    shots = data.get("shots")
    low_shots, high_shots = limits["shots"]
    if not isinstance(shots, list) or not low_shots <= len(shots) <= high_shots:
        issues.append(
            f"story has {len(shots) if isinstance(shots, list) else 0} shots; it needs {low_shots}–{high_shots}"
        )
        return issues
    seen, covered = set(), set()
    # 有一镜的结构坏到没法继续看时，后面的"未覆盖的学习目标""总时长"都不再可信，跳过它们免得报假错。
    blocked = False
    durations_ok = True
    for shot in shots:
        if not isinstance(shot, dict):
            issues.append("every shots[] entry must be an object")
            blocked = True
            continue
        sid, duration = shot.get("id"), shot.get("duration")
        if not isinstance(sid, str) or not re.fullmatch("[a-z][a-z0-9-]{1,47}", sid):
            issues.append(
                f'shot id invalid: {sid!r}; use 2-48 chars of lowercase a-z, digits or hyphen, starting with a letter (e.g. "violet-limit")'
            )
            blocked = True
            continue
        if sid in seen:
            issues.append(
                f"shot id invalid: {sid!r} is used twice; shot ids must be unique"
            )
            continue
        seen.add(sid)
        if not _number(duration) or not 4 <= duration <= 30:
            issues.append(
                f"{sid}: duration {duration!r}s is invalid; each shot must be 4–30s. Split or merge shots"
            )
            blocked = True
            durations_ok = False
            continue
        # Beats replace start_image / end_image / must_see (they are derived from them, contract_view); runs started
        # before beats existed keep the three free-text fields.
        if "beats" in shot or limits.get("beats_required"):
            issues.extend(beat_issues(sid, shot.get("beats"), duration))
            if limits.get("beat_invariants_required"):
                for i, beat in enumerate(shot.get("beats") or []):
                    if (
                        isinstance(beat, dict)
                        and not str(beat.get("invariant") or "").strip()
                    ):
                        issues.append(
                            f"{sid}: beats[{i}].invariant is required for this run; give the observable teaching relation, quantities and conditions, independent of incidental placement"
                        )
            needed = ("story_function", "transition_to_next", "scientific_boundary")
        else:
            needed = (
                "story_function",
                "start_image",
                "end_image",
                "transition_to_next",
                "must_see",
                "scientific_boundary",
            )
        for key in needed:
            try:
                _text(shot.get(key), "shot." + key)
            except VideoError as error:
                issues.append(str(error))
        education = shot.get("education")
        if not isinstance(education, dict) or not isinstance(
            education.get("goal_ids"), list
        ):
            issues.append(
                f"{sid}: education must be {{goal_ids: [...], explanation, visual_evidence}}"
            )
        else:
            unknown = [g for g in education["goal_ids"] if g not in goal_ids]
            if unknown:
                issues.append(
                    f"{sid}: education.goal_ids {unknown} are not learning goal ids; use {sorted(goal_ids)}"
                )
            for key in ("explanation", "visual_evidence"):
                try:
                    _text(education.get(key), "education." + key)
                except VideoError as error:
                    issues.append(str(error))
            covered.update(g for g in education["goal_ids"] if isinstance(g, str))
        actions = shot.get("action_timeline")
        if not isinstance(actions, list) or len(actions) < 3:
            issues.append(
                f"{sid}: action_timeline has {len(actions) if isinstance(actions, list) else 0} actions; it needs at least 3"
            )
        else:
            for action in actions:
                if not isinstance(action, dict):
                    issues.append(
                        f"{sid}: each action must be an object {{at, action, focus}}"
                    )
                    continue
                at = action.get("at")
                if (
                    not _number(at)
                    or not 0 <= at <= duration
                    or not action.get("action")
                    or not action.get("focus")
                ):
                    issues.append(
                        f"{sid}: action at={at!r} is invalid; each action needs at (0–{duration}s), action and focus"
                    )
        captions = shot.get("captions")
        if not isinstance(captions, list) or not captions:
            issues.append(f"{sid}: captions is empty; give [{{start, end, zh, en}}]")
            continue
        last = 0
        for cap in captions:
            if not isinstance(cap, dict):
                issues.append(
                    f"{sid}: each caption must be an object {{start, end, zh, en}}"
                )
                continue
            start, end = cap.get("start"), cap.get("end")
            if (
                not _number(start)
                or not _number(end)
                or not 0 <= start < end <= duration
                or start < last
            ):
                issues.append(
                    f"{sid}: caption {start!r}–{end!r}s is invalid; need 0 ≤ start < end ≤ {duration}s, in order, no overlap (previous ended at {last}s)"
                )
                continue
            for key in ("zh", "en"):
                try:
                    _text(cap.get(key), "caption." + key)
                except VideoError as error:
                    issues.append(str(error))
            if not isinstance(cap.get("zh"), str) or not isinstance(cap.get("en"), str):
                last = end
                continue
            if not include_pace:
                last = end
                continue
            zh_rate = reading_units(cap["zh"]) / (end - start)
            en_rate = len(cap["en"].split()) / (end - start)
            if zh_rate > ZH_TARGET * READ_SLACK or en_rate > EN_TARGET * READ_SLACK:
                span = end - start
                over = " and ".join(
                    x
                    for x, bad in (
                        ("Chinese", zh_rate > ZH_TARGET * READ_SLACK),
                        ("English", en_rate > EN_TARGET * READ_SLACK),
                    )
                    if bad
                )
                nz = reading_units(cap["zh"])
                ne = len(cap["en"].split())
                issues.append(
                    f"{sid}: caption {start}–{end}s reads too fast ({over} is over): {nz:g} zh reading units and {ne} en words in {span:g}s "
                    f"(target {ZH_TARGET:g} chars/s and {EN_TARGET:g} words/s, hard cap {ZH_TARGET * READ_SLACK:.2f} and {EN_TARGET * READ_SLACK:.2f}, "
                    f"so at most {int(span * ZH_TARGET * READ_SLACK)} chars and {int(span * EN_TARGET * READ_SLACK)} words fit here; "
                    f"cut to that many, or give it at least {math.ceil(max(nz / ZH_TARGET, ne / EN_TARGET) * 10 + 0.5) / 10:.1f}s). 现文：{cap['zh']!r}"
                )
            last = end
    if not blocked and covered != goal_ids:
        issues.append(
            "uncovered learning goals: " + ", ".join(sorted(goal_ids - covered))
        )
    low, high = limits["film_seconds"]
    _, hard_high = hard_film_seconds(limits)
    if durations_ok and include_film:
        total = sum(shot["duration"] for shot in shots)
        if not low <= total <= hard_high:
            issues.append(
                f"film is {total:g}s; it must be {low:g}–{hard_high:g}s (aim for {low:g}–{high:g}s). Adjust shot durations"
            )
    if data.get("hero_shot_id") not in seen:
        issues.append(
            f"hero_shot_id {data.get('hero_shot_id')!r} is not a shot id; use one of {sorted(seen)}"
        )
    return issues


def validate_story(data, limits=None):
    problems = story_shape_issues(data, limits)
    if problems:
        raise VideoError(problems[0])
    return data


class DirectorSession:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / "director-session.json"
        self.state = (
            json.loads(self.path.read_text())
            if self.path.exists()
            else {
                "schema": 2,
                "story": None,
                "story_review": None,
                "components": {},
                "previews": {},
                "reviews": {},
                "status": "designing",
                "model_calls": 0,
                "tool_calls": 0,
                "usage": [],
            }
        )

    def persist(self):
        _save(self.path, self.state)

    def log(self, kind, **data):
        with (self.folder / "director-events.jsonl").open("a") as stream:
            stream.write(json.dumps({"kind": kind, **data}, ensure_ascii=False) + "\n")

    def limits(self):
        from .production import limits

        return limits(self.state)

    def set_story(self, story):
        validate_story(story, self.limits())
        key = digest(story)
        if (
            self.state.get("story_key") != key
            or self.state.get("policy_key") != POLICY_KEY
        ):
            self.state.update(
                story=story,
                story_key=key,
                policy_key=POLICY_KEY,
                story_review=None,
                previews={},
                reviews={},
                status="story_needs_review",
            )
        self.persist()
        _save(self.folder / "story-current.json", story)
        if not (self.folder / "story-initial.json").exists():
            _save(self.folder / "story-initial.json", story)
        return key

    def effective_story(self):
        """The approved story with reviewed subtitle corrections applied.

        Corrections found during visual work are kept beside the approved
        story (which stays bound to its editorial review) and used everywhere
        subtitles are rendered, reviewed or exported.
        """
        story = self.state.get("story")
        fixes = self.state.get("caption_corrections") or {}
        theme = self.state.get(
            "theme"
        )  # the film's visual theme, chosen in the storyboard
        subject = self.state.get(
            "subject_required"
        )  # runs started with the component library must declare a main subject
        beats = bool(story) and any(
            isinstance(shot.get("beats"), list) for shot in story["shots"]
        )
        geometry = self.state.get("geometry_contracts") or {}
        models = self.state.get("model_contracts") or {}
        calculations = self.state.get("calculation_contracts") or {}
        strict_regions = self.state.get("strict_regions")
        board_contracts = self.state.get("board_render_contracts") or {}
        if not story or (
            not fixes
            and not theme
            and not subject
            and not beats
            and not geometry
            and not models
            and not calculations
            and not strict_regions
            and not story.get("teaching_model")
        ):
            return story
        story = copy.deepcopy(story)
        story["shots"] = [contract_view(shot) for shot in story["shots"]]
        from .teaching_model import shot_view

        story["shots"] = [shot_view(story, shot) for shot in story["shots"]]
        for shot in story["shots"]:
            if strict_regions:
                shot["strict_regions"] = True
                shot.update(copy.deepcopy(board_contracts.get(shot["id"], {})))
            if shot["id"] in geometry:
                shot["geometry"] = copy.deepcopy(geometry[shot["id"]])
            if shot["id"] in models:
                shot["model_relations"] = copy.deepcopy(models[shot["id"]])
            if shot["id"] in calculations:
                if shot.get("teaching_calculation_id") and calculations[shot["id"]][
                    "source"
                ] != shot.get("calculation_source"):
                    raise VideoError(
                        "teaching calculation changed upstream; stale drawing override must be revised"
                    )
                shot["calculation_source"] = calculations[shot["id"]]["source"]
            if theme:
                shot["theme"] = theme
            if subject:
                shot["subject_required"] = True
            if shot["id"] in fixes:
                shot["captions"] = copy.deepcopy(fixes[shot["id"]]["captions"])
        return story

    def shot(self, sid):
        if not self.state.get("story"):
            raise VideoError("write the whole story first")
        shot = next(
            (shot for shot in self.effective_story()["shots"] if shot["id"] == sid),
            None,
        )
        if not shot:
            raise VideoError(
                f"unknown shot id {sid!r}; shot ids are {[row['id'] for row in self.state['story']['shots']]}"
            )
        return shot

    def feedback_key(self, sid):
        path = self.folder / f"director-note-{sid}.md"
        return digest(path.read_text()) if path.exists() else None

    def accept_story_review(self, review):
        if not self.state.get("story"):
            raise VideoError("write the whole story first")
        validate_story(self.state["story"], self.limits())
        if self.state.get("policy_key") != POLICY_KEY:
            raise VideoError(
                "production requirements changed; submit the current story first"
            )
        validate_review(review)
        if review.get("story_key", self.state["story_key"]) != self.state["story_key"]:
            raise VideoError("story review is stale")
        self.state["story_review"] = {
            **review,
            "story_key": self.state["story_key"],
            "policy_key": POLICY_KEY,
        }
        self.persist()
        return self.state["story_review"]

    def assert_story_reviewed(self):
        review = self.state.get("story_review") or {}
        if (
            self.state.get("policy_key") != POLICY_KEY
            or review.get("policy_key") != POLICY_KEY
        ):
            raise VideoError(
                "production requirements changed; create and review a new script under the current requirements"
            )
        validate_story(self.state.get("story"), self.limits())
        if (
            review.get("story_key") != self.state.get("story_key")
            or review.get("pass") is not True
        ):
            raise VideoError(
                "complete story must be actually reviewed before shot work"
            )
        if review.get("kind") == "research_editorial":
            self._assert_editorial_review(review)
            return
        validate_review(review)

    def accept_editorial_story(self, editorial):
        """Transfer real dual-review evidence; never invent a visual verdict."""
        editorial.assert_reviewed()
        if editorial.state["status"] != "story_ready_for_visual_development":
            raise VideoError("editorial agent must submit its reviewed story first")
        if (
            editorial.state.get("production")
            and self.state.get("production") != editorial.state["production"]
        ):
            self.state["production"] = editorial.state["production"]
        self.set_story(editorial.state["story"])
        review = {
            "kind": "research_editorial",
            "pass": True,
            "story_key": self.state["story_key"],
            "policy_key": POLICY_KEY,
            "editorial_key": editorial.state["story_key"],
            "editorial_folder": str(editorial.folder.resolve()),
        }
        self._assert_editorial_review(review)
        self.state["story_review"] = review
        self.persist()

    def _assert_editorial_review(self, review):
        from .editorial import EditorialSession

        path = Path(review["editorial_folder"]) / "editorial-session.json"
        if not path.is_file():
            raise VideoError("editorial review evidence unavailable")
        data = json.loads(path.read_text())
        editorial = EditorialSession(path.parent, data["topic"])
        editorial.assert_reviewed()
        if (
            editorial.state["status"] != "story_ready_for_visual_development"
            or review["editorial_key"] != editorial.state["story_key"]
            or digest(editorial.state["story"]) != self.state["story_key"]
        ):
            raise VideoError(
                "editorial story/review changed; transfer current evidence again"
            )

    def write_component(self, sid, source):
        from ..render.canvas import validate_source

        self.assert_story_reviewed()
        shot = self.shot(sid)
        validate_source(source)
        key = identity(shot, source)
        if self.state["components"].get(sid, {}).get("identity") != key:
            self.state["components"][sid] = {"identity": key, "source": source}
            self.state["previews"].pop(sid, None)
            self.state["reviews"].pop(sid, None)
        self.state["status"] = "crafting"
        self.persist()
        return key

    def accept_review(self, sid, review):
        self.assert_story_reviewed()
        preview = self.state["previews"].get(sid) or {}
        source = self.state["components"].get(sid, {}).get("source", "")
        key = identity(self.shot(sid), source)
        if preview.get("identity") != key:
            raise VideoError("review requires current actual preview")
        if review.get("identity", key) != key:
            raise VideoError("review identity is stale")
        validate_review(review)
        accepted = {
            **review,
            "identity": key,
            "policy_key": POLICY_KEY,
            "feedback_key": self.feedback_key(sid),
            "pass": bool(review["pass"] and preview["technical_pass"]),
        }
        self.state["reviews"][sid] = accepted
        self.persist()
        return accepted

    def missing(self):
        missing = []
        for shot in (self.effective_story() or {}).get("shots", []):
            source = self.state["components"].get(shot["id"], {}).get("source", "")
            review = self.state["reviews"].get(shot["id"], {})
            if self.state.get("strict_regions"):
                preview = self.state.get("previews", {}).get(shot["id"], {})
                if (
                    not source
                    or not preview.get("technical_pass")
                    or preview.get("identity") != identity(shot, source)
                ):
                    missing.append(shot["id"])
                continue
            if (
                not source
                or review.get("identity") != identity(shot, source)
                or review.get("pass") is not True
                or review.get("policy_key") != POLICY_KEY
                or review.get("feedback_key") != self.feedback_key(shot["id"])
            ):
                missing.append(shot["id"])
        return missing
