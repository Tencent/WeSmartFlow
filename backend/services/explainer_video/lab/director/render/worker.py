"""Credential-free offline Canvas worker for agent-authored draw(t) components.

No provider clients or database imports. Source is checked in the parent and
browser requests are blocked. This is a bounded process, not an OS sandbox.
"""

import base64
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from playwright.sync_api import sync_playwright

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))  # the director root: checks.layout
DOCS = HERE.parent / "docs"


def key_frames(keys, duration):
    """KEY_FRAMES from the shot source: 3–6 [seconds, "what is fully shown"], in range and apart."""
    if not isinstance(keys, list) or not 3 <= len(keys) <= 6:
        raise RuntimeError(
            f'KEY_FRAMES must list 3–6 moments as [seconds, "what is fully shown at that moment"]; got {len(keys) if isinstance(keys, list) else type(keys).__name__}'
        )
    rows = []
    for i, k in enumerate(keys):
        if not (
            isinstance(k, list)
            and len(k) == 2
            and isinstance(k[0], (int, float))
            and isinstance(k[1], str)
            and len(k[1].strip()) >= 4
        ):
            raise RuntimeError(
                f'KEY_FRAMES[{i}] must be [seconds, "what is fully shown"] with a description of at least 4 characters'
            )
        if not 0.3 <= k[0] <= duration - 0.3:
            raise RuntimeError(
                f"KEY_FRAMES[{i}] at {k[0]}s is outside 0.3–{duration - 0.3:.1f}s of this {duration}s shot"
            )
        rows.append((round(float(k[0]), 3), k[1].strip()))
    rows.sort()
    for a, b in zip(rows, rows[1:]):
        if b[0] - a[0] < 0.5:
            raise RuntimeError(
                f"KEY_FRAMES at {a[0]}s and {b[0]}s are less than 0.5s apart; pick distinct moments"
            )
    return rows


def unsettled(declared, states, captions):
    """A key frame must not catch text mid-fade: that is what the reviewer would misread."""
    issues = []
    for (t, shows), state in zip(declared, states):
        caption_flagged = False
        for label in state["labels"]:
            a = label.get("alpha", 1)
            if label.get("role") == "caption":
                if a < 0.98 and not caption_flagged:
                    caption_flagged = True
                    cap = next(
                        (c for c in captions if c["start"] <= t < c["end"]), None
                    )
                    hint = (
                        f"its subtitle runs {cap['start']}–{cap['end']}s and is fully shown from {cap['start'] + 0.25:.2f}s to {cap['end'] - 0.25:.2f}s"
                        if cap
                        else "move the key frame"
                    )
                    issues.append(
                        {
                            "kind": "key_frame_in_transition",
                            "seconds": t,
                            "text": label["text"][:40],
                            "evidence": f'key frame at {t}s ("{shows[:40]}") catches the subtitle mid-fade ({a:.0%} opacity); {hint}',
                        }
                    )
            elif 0.03 < a < 0.92:
                issues.append(
                    {
                        "kind": "key_frame_in_transition",
                        "seconds": t,
                        "text": label["text"][:40],
                        "evidence": f'key frame at {t}s ("{shows[:40]}") catches label "{label["text"][:30]}" at {a:.0%} opacity; key frames must show elements fully, so move it to when the label is fully shown or gone',
                    }
                )
    return issues


def _build_host_html() -> str:
    geo_atlas_path = HERE / "geo_atlas.js"
    geo_atlas_src = (
        geo_atlas_path.read_text(encoding="utf-8").replace("</script", "<\\/script")
        + "\n"
        if geo_atlas_path.is_file()
        else ""
    )
    return (
        "<!doctype html><meta charset=\"utf-8\"><meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; script-src 'unsafe-inline' 'unsafe-eval'; img-src data:; style-src 'unsafe-inline'; connect-src 'none';\"><style>body{margin:0;background:#07101b}canvas{display:block}</style><canvas id=\"scene\"></canvas><script>"
        + (HERE / "data_model.js").read_text().replace("</script", "<\\/script")
        + "\n"
        + geo_atlas_src
        + (HERE / "canvas_host.js").read_text().replace("</script", "<\\/script")
        + "</script>"
    )


def _execute_request(page, request: dict, errors: list) -> dict:
    payload = request["payload"]
    verify_only = bool(request.get("verify_only") and not request.get("video"))
    skip_pixel_underlay = bool(request.get("skip_pixel_underlay", False))
    pixel_mode = str(
        request.get("pixel_mode") or ("keyframes" if skip_pixel_underlay else "all")
    )
    directory = Path(request["directory"]) if request.get("directory") else None
    if directory is not None and not verify_only:
        directory.mkdir(parents=True, exist_ok=True)
    payload.setdefault("aesthetic", json.loads((DOCS / "aesthetic.json").read_text()))
    enc = None
    started = time.monotonic()
    try:
        page.evaluate("()=>window.__setStageFit && window.__setStageFit(null)")
        page.evaluate("(p)=>window.__setupDirector(p)", payload)
        layout_adjustments = []
        if payload["shot"].get("strict_regions") and page.evaluate(
            "() => window.__hasMovableLayout()"
        ):
            fps = request.get("fps", 24)
            frame_count = round(payload["shot"]["duration"] * fps)
            for start in range(0, frame_count, fps * 4):
                page.evaluate(
                    "([start, end, fps]) => window.__measureLayoutFrames(start, end, fps)",
                    [start, min(start + fps * 4, frame_count), fps],
                )
            layout_adjustments = page.evaluate("() => window.__resolveMovableLayout()")
        declared = None
        keys = page.evaluate("()=>window.__keyFrames()")
        if keys is not None:
            declared = key_frames(keys, payload["shot"]["duration"])
        # Review frames are the moments the author declared; older sources fall back to fixed samples.
        times = request.get("times") or (
            [t for t, _ in declared]
            if declared
            else [
                payload["shot"]["duration"] * q
                for q in (0.08, 0.25, 0.42, 0.58, 0.75, 0.92)
            ]
        )
        skip_checks = bool(request.get("skip_checks") and request.get("video"))
        states = []
        caption_checks = []
        layout_issues = []
        relation_observations = []
        motion_times = [
            round(payload["shot"]["duration"] * (i + 0.5) / 8, 3) for i in range(8)
        ]
        layout_times = set()
        deterministic = True
        shot_actors_map = {}
        ink_summary = {
            "mean_ink_ratio": 0.0,
            "max_ink_ratio": 0.0,
            "distinct_ink_states": 0,
            "non_hollow": False,
        }
        if not skip_checks:
            probe = times[len(times) // 2]
            if verify_only:
                deterministic = bool(
                    page.evaluate(
                        """([probe, ts]) => {
                            const ref = JSON.stringify(window.__directorState(probe, false));
                            for (let i = ts.length - 1; i >= 0; i--) {
                                window.__directorState(ts[i], false);
                            }
                            return ref === JSON.stringify(window.__directorState(probe, false));
                        }""",
                        [probe, times],
                    )
                )
            else:
                deterministic = bool(
                    page.evaluate(
                        """([probe, ts]) => {
                            const ref = window.__directorFrame(probe, false);
                            for (let i = ts.length - 1; i >= 0; i--) {
                                window.__directorState(ts[i], false);
                            }
                            return ref === window.__directorFrame(probe, false);
                        }""",
                        [probe, times],
                    )
                )
            kf_by_time = {}
            run_kf_pixel = pixel_mode in ("all", "keyframes", "sampled")
            if verify_only:
                ink_indices = (
                    {0, len(times) // 2, len(times) - 1}
                    if pixel_mode == "minimal" and len(times) > 3
                    else set(range(len(times)))
                )
                kf_flags = [i in ink_indices for i in range(len(times))]
                kf_rows = page.evaluate(
                    """([ts, inkFlags, runPixel]) => ts.map((t, i) => {
                        const state = window.__directorState(t, true, true);
                        const ink = inkFlags[i] ? window.__directorInk(t) : null;
                        const px = runPixel ? window.__underlayAndBands(t) : {underlay: null, bands: null};
                        return {state, ink, underlay: px.underlay, bands: px.bands};
                    })""",
                    [times, kf_flags, run_kf_pixel],
                )
                for t_kf, row in zip(times, kf_rows):
                    st = row["state"]
                    if row["ink"] is not None:
                        st["ink"] = row["ink"]
                    states.append(st)
                    kf_by_time[round(float(t_kf), 4)] = row
            else:
                for i, t in enumerate(times):
                    row = page.evaluate(
                        "([t, rp]) => window.__directorKeyframe(t, rp)",
                        [t, run_kf_pixel],
                    )
                    (directory / f"frame-{i:02}.jpg").write_bytes(
                        base64.b64decode(row["frame"])
                    )
                    (directory / f"visual-{i:02}.jpg").write_bytes(
                        base64.b64decode(row["visual"])
                    )
                    st = row["state"]
                    st["ink"] = row["ink"]
                    states.append(st)
                    kf_by_time[round(float(t), 4)] = {
                        "state": st,
                        "underlay": row["underlay"],
                        "bands": row["bands"],
                    }
            ink_ratios = []
            edge_ratios = []
            ink_sigs = set()
            label_sigs = set()
            measured_frames = 0
            non_empty_frames = 0
            for st in states:
                vis_lbs = tuple(
                    sorted(
                        (
                            str(lb.get("text") or "").strip()[:48],
                            round(float(lb["bounds"][0]) / 16)
                            if isinstance(lb.get("bounds"), list)
                            and len(lb["bounds"]) == 4
                            else 0,
                            round(float(lb["bounds"][1]) / 16)
                            if isinstance(lb.get("bounds"), list)
                            and len(lb["bounds"]) == 4
                            else 0,
                        )
                        for lb in (st.get("labels") or [])
                        if isinstance(lb, dict)
                        and lb.get("role") != "caption"
                        and float(lb.get("alpha", 1.0)) >= 0.25
                        and str(lb.get("text") or "").strip()
                    )
                )
                label_sigs.add(vis_lbs)
                ink_map = st.get("ink")
                if not isinstance(ink_map, dict):
                    continue
                measured_frames += 1
                bits = ink_map.get("bits")
                edges = ink_map.get("edges")
                ratio = 0.0
                edge_r = 0.0
                if isinstance(bits, str) and bits:
                    ratio = bits.count("1") / len(bits)
                    ink_sigs.add(bits)
                if isinstance(edges, str) and edges:
                    edge_r = edges.count("1") / len(edges)
                ink_ratios.append(ratio)
                edge_ratios.append(edge_r)
                if ratio >= 0.003 or edge_r >= 0.002:
                    non_empty_frames += 1
            mean_ink = sum(ink_ratios) / max(1, len(ink_ratios))
            mean_edge = sum(edge_ratios) / max(1, len(edge_ratios))
            has_motion = (
                (len(ink_sigs) >= 2 or len(label_sigs) >= 2)
                if measured_frames >= 2
                else (non_empty_frames >= 1)
            )
            ink_summary = {
                "mean_ink_ratio": round(mean_ink, 4),
                "max_ink_ratio": round(max(ink_ratios, default=0.0), 4),
                "mean_edge_ratio": round(mean_edge, 4),
                "max_edge_ratio": round(max(edge_ratios, default=0.0), 4),
                "distinct_ink_states": len(ink_sigs),
                "distinct_label_states": len(label_sigs),
                "measured_keyframes": measured_frames,
                "non_empty_keyframes": non_empty_frames,
                "has_visual_motion": has_motion,
                "non_hollow": (
                    measured_frames > 0
                    and non_empty_frames >= max(1, (measured_frames + 1) // 2)
                    and (mean_ink >= 0.003 or mean_edge >= 0.002)
                ),
            }
            cap_times = [
                (cap["start"] + cap["end"]) / 2
                for cap in payload["shot"].get("captions", [])
            ]
            if cap_times:
                cap_obs = page.evaluate(
                    "ts => ts.map(t => window.__directorState(t, true).caption_layout)",
                    cap_times,
                )
                for at, cl in zip(cap_times, cap_obs):
                    caption_checks.append({"seconds": at, "caption_layout": cl})
            # Sweep the actual drawing across the shot; six review thumbnails alone can
            # miss a transient label collision between action or caption boundaries.
            from checks.layout import inspect_layout

            duration = payload["shot"]["duration"]
            daily_readability = bool(payload["shot"].get("strict_regions"))
            req_hz = request.get("sweep_hz")
            sweep_hz = float(req_hz) if req_hz else (4 if daily_readability else 2)
            layout_times = {
                round(i / sweep_hz, 4)
                for i in range(max(1, math.ceil(duration * sweep_hz)))
            }
            for t_kf in times:
                layout_times.add(round(float(t_kf), 4))
            for cap in payload["shot"].get("captions", []):
                layout_times.add(round((cap["start"] + cap["end"]) / 2, 4))
            for row in payload["shot"].get("action_timeline", []):
                for offset in (0, 0.15, 0.5):
                    layout_times.add(
                        round(min(duration - 0.001, row["at"] + offset), 4)
                    )
            from checks.layout import (
                attribute_band_ink,
                attribute_label_ink,
                text_over_graphics,
                faint_text,
                low_contrast,
                text_masks_graphics,
                heading_band,
                not_within,
                caption_band,
            )

            if daily_readability:
                fps = request["fps"]
                frame_count = round(duration * fps)
                seen = set()
                for start in range(0, frame_count, fps * 4):
                    rows = page.evaluate(
                        "([start, end, fps]) => window.__sceneRegionCheck(start, end, fps)",
                        [start, min(start + fps * 4, frame_count), fps],
                    )
                    for row in rows:
                        key = (row["kind"], *row["collision_key"])
                        if key not in seen:
                            layout_issues.append(row)
                            seen.add(key)
            if payload["shot"].get("calculation_source") and not any(
                state.get("calculation_model")
                and any(
                    binding.get("model") == state["calculation_model"]
                    and binding.get("alpha", 0) >= 0.95
                    for binding in (state.get("model_bindings") or {}).values()
                )
                for state in states
            ):
                layout_issues.append(
                    {
                        "kind": "calculation_binding_missing",
                        "severity": "blocker",
                        "evidence": "已保存共同计算，但关键帧没有实际图元消费它；用A.calculation().ref(node)驱动图形/读数，不能另抄公式或只返回已计算。",
                    }
                )
            from checks.scene_geometry import check as check_geometry
            from checks.model_relations import (
                checks as check_models,
                issues as model_issues,
            )

            geometry_requirements = payload["shot"].get("geometry") or []
            model_requirements = payload["shot"].get("model_relations") or []
            internal_requirements = []
            visible_requirements = []
            for requirement in model_requirements:
                if any("object" in requirement[side] for side in ("left", "right")):
                    visible_requirements.append(requirement)
                else:
                    internal_requirements.append(requirement)
            for requirement in geometry_requirements + model_requirements:
                for offset in (0, 0.15):
                    layout_times.add(
                        round(
                            min(duration - 0.001, requirement["when"][0] + offset),
                            4,
                        )
                    )
            underlays = []
            scene_labels = []
            bands = []
            placements = []
            low_bands = []
            seen_card_conflicts = set()
            seen_st_conflicts = set()
            shot_actors_map = {}
            sorted_layout_times = sorted(layout_times)
            batched_map = {}
            missing_ts = []
            for at in sorted_layout_times:
                if at in kf_by_time:
                    batched_map[at] = kf_by_time[at]
                else:
                    missing_ts.append(at)
            # In "sampled" mode, run heavy pixel readbacks on keyframes + ~1Hz sweep points
            # while keeping full 2Hz/4Hz geometric state checks across all timestamps.
            sampled_pixel_ts: set[float] = set()
            if pixel_mode == "sampled" and missing_ts:
                last_px_t = -999.0
                for at in missing_ts:
                    if at - last_px_t >= 1.25:
                        sampled_pixel_ts.add(at)
                        last_px_t = at
            chunk_size = 24
            for cs in range(0, len(missing_ts), chunk_size):
                sub_ts = missing_ts[cs : cs + chunk_size]
                if pixel_mode == "all":
                    px_flags = [True] * len(sub_ts)
                elif pixel_mode == "sampled":
                    px_flags = [at in sampled_pixel_ts for at in sub_ts]
                else:
                    px_flags = [False] * len(sub_ts)
                rows = page.evaluate(
                    """([ts, pxFlags]) => ts.map((t, i) => {
                        const state = window.__directorState(t, true);
                        const px = pxFlags[i] ? window.__underlayAndBands(t) : {underlay: null, bands: null};
                        return {state, underlay: px.underlay, bands: px.bands};
                    })""",
                    [sub_ts, px_flags],
                )
                for at, row in zip(sub_ts, rows):
                    batched_map[at] = row
            batched_samples = [batched_map[at] for at in sorted_layout_times]
            for at, sample in zip(sorted_layout_times, batched_samples):
                observed = sample["state"]
                # 零耗时拦截封闭 A.card 内叠画 A.text/A.math 或卡片互压（改用 A.container 或 A.card({lines:[...]})）
                cboxes = [
                    cb
                    for cb in (observed.get("card_boxes") or [])
                    if isinstance(cb, dict)
                    and (cb.get("alpha") or 0) >= 0.3
                    and isinstance(cb.get("box"), list)
                    and len(cb["box"]) == 4
                ]
                if cboxes:
                    for lb in observed.get("labels") or []:
                        if (
                            lb.get("role") in ("card", "caption")
                            or lb.get("isHeading")
                            or (lb.get("alpha") or 0) < 0.3
                            or not lb.get("bounds")
                            or not str(lb.get("text") or "").strip()
                        ):
                            continue
                        ax0, ay0, ax1, ay1 = lb["bounds"]
                        a_area = max(1.0, (ax1 - ax0) * (ay1 - ay0))
                        for cb in cboxes:
                            bx0, by0, bx1, by1 = cb["box"]
                            iw = min(ax1, bx1) - max(ax0, bx0)
                            ih = min(ay1, by1) - max(ay0, by0)
                            if iw >= 4 and ih >= 4 and (iw * ih) >= 0.20 * a_area:
                                ltxt = str(lb["text"]).strip()[:36]
                                ctitle = str(cb.get("title") or "")[:30]
                                ckey = ("text_on_card", ltxt, ctitle)
                                if ckey not in seen_card_conflicts:
                                    seen_card_conflicts.add(ckey)
                                    layout_issues.append(
                                        {
                                            "kind": "text_on_card",
                                            "seconds": at,
                                            "text": ltxt,
                                            "bounds": lb["bounds"],
                                            "evidence": f'文字/公式"{ltxt}"叠画在封闭卡片"{ctitle}"内部！请改用 A.container(ctx,x,y,w,h,{{label}}) 放公式/子内容，或把多行文案写入 A.card(..., {{ lines:[...] }})',
                                        }
                                    )
                                break
                    for ci in range(len(cboxes)):
                        ax0, ay0, ax1, ay1 = cboxes[ci]["box"]
                        a_area = max(1.0, (ax1 - ax0) * (ay1 - ay0))
                        for cj in range(ci + 1, len(cboxes)):
                            bx0, by0, bx1, by1 = cboxes[cj]["box"]
                            b_area = max(1.0, (bx1 - bx0) * (by1 - by0))
                            iw = min(ax1, bx1) - max(ax0, bx0)
                            ih = min(ay1, by1) - max(ay0, by0)
                            smaller = min(a_area, b_area)
                            if (
                                iw >= 4
                                and ih >= 4
                                and (
                                    (iw * ih) >= 0.04 * smaller
                                    or (iw >= 24 and ih >= 8)
                                    or (ih >= 24 and iw >= 8)
                                )
                            ):
                                ta = str(cboxes[ci].get("title") or "")[:30]
                                tb = str(cboxes[cj].get("title") or "")[:30]
                                ckey = ("card_overlap", ta, tb)
                                if ckey not in seen_card_conflicts:
                                    seen_card_conflicts.add(ckey)
                                    abox = ",".join(
                                        str(round(v)) for v in cboxes[ci]["box"]
                                    )
                                    bbox = ",".join(
                                        str(round(v)) for v in cboxes[cj]["box"]
                                    )
                                    layout_issues.append(
                                        {
                                            "kind": "card_overlap",
                                            "seconds": at,
                                            "text": f"{ta} / {tb}",
                                            "evidence": f'卡片"{ta}"[{abox}]与卡片"{tb}"[{bbox}]互相重叠({round(iw)}×{round(ih)}px)！请加大卡片间距或调整高度；若外框包内卡请用 A.container',
                                        }
                                    )
                cont_boxes = [
                    cb
                    for cb in (observed.get("container_boxes") or [])
                    if isinstance(cb, dict)
                    and (cb.get("alpha") or 0) >= 0.3
                    and isinstance(cb.get("box"), list)
                    and len(cb["box"]) == 4
                ]
                for ci in range(len(cont_boxes)):
                    co = cont_boxes[ci]
                    cx0, cy0, cx1, cy1 = co["box"]
                    ctitle = str(co.get("title") or "container")[:30]
                    for cj in range(ci + 1, len(cont_boxes)):
                        c2 = cont_boxes[cj]
                        dx0, dy0, dx1, dy1 = c2["box"]
                        # 跳过合法嵌套容器
                        if (
                            cx0 - 4 <= dx0
                            and cy0 - 4 <= dy0
                            and cx1 + 4 >= dx1
                            and cy1 + 4 >= dy1
                        ) or (
                            dx0 - 4 <= cx0
                            and dy0 - 4 <= cy0
                            and dx1 + 4 >= cx1
                            and dy1 + 4 >= cy1
                        ):
                            continue
                        iw = min(cx1, dx1) - max(cx0, dx0)
                        ih = min(cy1, dy1) - max(cy0, dy0)
                        if iw >= 8 and ih >= 8:
                            t2 = str(c2.get("title") or "container")[:30]
                            ckey = ("container_overlap", ctitle, t2)
                            if ckey not in seen_card_conflicts:
                                seen_card_conflicts.add(ckey)
                                layout_issues.append(
                                    {
                                        "kind": "card_overlap",
                                        "seconds": at,
                                        "text": f"{ctitle} / {t2}",
                                        "evidence": f'容器"{ctitle}"与容器"{t2}"互相重叠({round(iw)}×{round(ih)}px)！请错开容器坐标',
                                    }
                                )
                    hdr = co.get("headerBox")
                    for cb in cboxes:
                        bx0, by0, bx1, by1 = cb["box"]
                        btitle = str(cb.get("title") or "")[:30]
                        if isinstance(hdr, list) and len(hdr) == 4:
                            hw = min(bx1, hdr[2]) - max(bx0, hdr[0])
                            hh = min(by1, hdr[3]) - max(by0, hdr[1])
                            if hw >= 6 and hh >= 6:
                                ckey = ("container_header_overlap", btitle, ctitle)
                                if ckey not in seen_card_conflicts:
                                    seen_card_conflicts.add(ckey)
                                    layout_issues.append(
                                        {
                                            "kind": "card_overlap",
                                            "seconds": at,
                                            "text": f"{btitle} / {ctitle}",
                                            "evidence": f'卡片"{btitle}"压住了容器"{ctitle}"顶部标题栏！框内卡片顶部 y 必须 >= {round(cy0 + 48)}',
                                        }
                                    )
                        mcx, mcy = (bx0 + bx1) / 2, (by0 + by1) / 2
                        if cx0 <= mcx <= cx1 and cy0 <= mcy <= cy1:
                            over = max(cx0 - bx0, cy0 - by0, bx1 - cx1, by1 - cy1)
                            if over > 8:
                                ckey = ("card_overflow_container", btitle, ctitle)
                                if ckey not in seen_card_conflicts:
                                    seen_card_conflicts.add(ckey)
                                    layout_issues.append(
                                        {
                                            "kind": "card_overlap",
                                            "seconds": at,
                                            "text": f"{btitle} -> {ctitle}",
                                            "evidence": f'子卡片"{btitle}"冲出了容器"{ctitle}"边界 {round(over)}px！请加大容器宽高或缩小子卡片',
                                        }
                                    )
                # ---- Full-Primitive Spatio-Temporal & Stage Collision Calculus ----
                for fa in observed.get("frame_actors") or []:
                    if isinstance(fa, dict) and fa.get("id"):
                        shot_actors_map.setdefault(str(fa["id"]), fa)
                for sti in observed.get("spatio_temporal_issues") or []:
                    if not isinstance(sti, dict):
                        continue
                    sk = str(sti.get("kind") or "spatio_temporal")
                    stxt = str(sti.get("text") or "")[:40]
                    dedup = (sk, stxt)
                    if dedup not in seen_st_conflicts:
                        seen_st_conflicts.add(dedup)
                        layout_issues.append(
                            {
                                "kind": sk,
                                "seconds": at,
                                "text": stxt,
                                **(
                                    {"bounds": sti["bounds"]}
                                    if isinstance(sti.get("bounds"), list)
                                    else {}
                                ),
                                "evidence": str(sti.get("evidence") or sk)[:280],
                            }
                        )
                sboxes = [
                    sb
                    for sb in (observed.get("stage_boxes") or [])
                    if isinstance(sb, dict)
                    and (sb.get("alpha") or 0) >= 0.25
                    and isinstance(sb.get("box"), list)
                    and len(sb["box"]) == 4
                ]
                if sboxes:
                    s_actors = [b for b in sboxes if b.get("kind") == "actor"]
                    s_quotes = [b for b in sboxes if b.get("kind") == "quote"]
                    s_badges = [
                        b
                        for b in sboxes
                        if b.get("kind") in ("banner", "year_badge", "year_bar")
                    ]
                    s_panels = [
                        b
                        for b in sboxes
                        if b.get("kind") in ("excerpt", "compare", "timeline")
                    ]
                    s_diagrams = [b for b in sboxes if b.get("kind") == "diagram"]
                    # 1. Actor vs Actor overlap (catches vertical stacking like Guo Kai on Li Mu!)
                    for ai in range(len(s_actors)):
                        a1 = s_actors[ai]
                        ax0, ay0, ax1, ay1 = a1["box"]
                        for aj in range(ai + 1, len(s_actors)):
                            a2 = s_actors[aj]
                            bx0, by0, bx1, by1 = a2["box"]
                            iw = min(ax1, bx1) - max(ax0, bx0)
                            ih = min(ay1, by1) - max(ay0, by0)
                            if iw >= 6 and ih >= 6:
                                n1 = str(a1.get("label") or a1.get("id") or "actor1")
                                n2 = str(a2.get("label") or a2.get("id") or "actor2")
                                ckey = ("actor_overlap", min(n1, n2), max(n1, n2))
                                if ckey not in seen_st_conflicts:
                                    seen_st_conflicts.add(ckey)
                                    layout_issues.append(
                                        {
                                            "kind": "actor_overlap",
                                            "seconds": at,
                                            "text": f"{n1} / {n2}",
                                            "bounds": a1["box"],
                                            "evidence": f'人物"{n1}"{[round(v) for v in a1["box"]]}与人物"{n2}"{[round(v) for v in a2["box"]]}互相重叠({round(iw)}×{round(ih)}px)！严禁竖直叠放人物，请改用水平槽位 D.actor(id, "left"|"center"|"right") 或分拍清场切镜',
                                        }
                                    )
                    # 2. Actor vs UI (cards, excerpts, compare, timeline, banners, quotes)
                    panel_box_keys = {
                        tuple(round(v) for v in pb["box"]) for pb in s_panels
                    }
                    unique_cboxes = [
                        cb
                        for cb in cboxes
                        if tuple(round(v) for v in cb["box"]) not in panel_box_keys
                    ]
                    ui_obstacles = []
                    for pbox in s_panels + s_badges + s_quotes:
                        ui_obstacles.append(
                            (
                                str(pbox.get("kind") or "ui"),
                                str(pbox.get("label") or pbox.get("kind") or "ui"),
                                pbox["box"],
                            )
                        )
                    for cb in unique_cboxes:
                        ui_obstacles.append(
                            ("card", str(cb.get("title") or "card")[:28], cb["box"])
                        )
                    for a1 in s_actors:
                        ax0, ay0, ax1, ay1 = a1["box"]
                        n1 = str(a1.get("label") or a1.get("id") or "actor")
                        for ukind, ulabel, ubox in ui_obstacles:
                            bx0, by0, bx1, by1 = ubox
                            iw = min(ax1, bx1) - max(ax0, bx0)
                            ih = min(ay1, by1) - max(ay0, by0)
                            if iw >= 8 and ih >= 8:
                                ckey = ("actor_ui_overlap", n1, ukind, ulabel)
                                if ckey not in seen_st_conflicts:
                                    seen_st_conflicts.add(ckey)
                                    layout_issues.append(
                                        {
                                            "kind": "actor_ui_overlap",
                                            "seconds": at,
                                            "text": f"{n1} / {ulabel}",
                                            "bounds": ubox,
                                            "evidence": f'人物"{n1}"{[round(v) for v in a1["box"]]}与{ukind}"{ulabel}"{[round(v) for v in ubox]}重叠({round(iw)}×{round(ih)}px)！严禁在人物上叠放卡片/时间轴/引文，如需右侧面板请设 layout:"left_panel" 并使用 D.panelBox',
                                        }
                                    )
                    # 3. Standalone text/token labels vs Actors
                    for lb in observed.get("labels") or []:
                        if (
                            lb.get("role") in ("caption", "card", "map_watermark")
                            or lb.get("isHeading")
                            or (lb.get("alpha") or 0) < 0.3
                            or not lb.get("bounds")
                            or not str(lb.get("text") or "").strip()
                        ):
                            continue
                        lx0, ly0, lx1, ly1 = lb["bounds"]
                        ltxt = str(lb["text"]).strip()[:30]
                        for a1 in s_actors:
                            ax0, ay0, ax1, ay1 = a1["box"]
                            iw = min(lx1, ax1) - max(lx0, ax0)
                            ih = min(ly1, ay1) - max(ly0, ay0)
                            if iw >= 6 and ih >= 6:
                                n1 = str(a1.get("label") or a1.get("id") or "actor")
                                ckey = ("actor_text_overlap", ltxt, n1)
                                if ckey not in seen_st_conflicts:
                                    seen_st_conflicts.add(ckey)
                                    layout_issues.append(
                                        {
                                            "kind": "actor_text_overlap",
                                            "seconds": at,
                                            "text": f"{ltxt} / {n1}",
                                            "bounds": lb["bounds"],
                                            "evidence": f'文字/标注"{ltxt}"压在人物"{n1}"身上({round(iw)}×{round(ih)}px)！人物说话请用 D.quote()，其他文字请移到远离人物的空白区',
                                        }
                                    )
                        # 4a. Standalone text vs top-left banner / year_badge / year_bar
                        for bd in s_badges:
                            bx0, by0, bx1, by1 = bd["box"]
                            iw = min(lx1, bx1) - max(lx0, bx0)
                            ih = min(ly1, by1) - max(ly0, by0)
                            if iw >= 6 and ih >= 6:
                                bn = str(bd.get("label") or bd.get("kind") or "badge")
                                ckey = ("badge_overlap", ltxt, bn)
                                if ckey not in seen_st_conflicts:
                                    seen_st_conflicts.add(ckey)
                                    layout_issues.append(
                                        {
                                            "kind": "badge_overlap",
                                            "seconds": at,
                                            "text": f"{ltxt} / {bn}",
                                            "bounds": lb["bounds"],
                                            "evidence": f'文字"{ltxt}"与角标"{bn}"{[round(v) for v in bd["box"]]}重叠({round(iw)}×{round(ih)}px)！请避开左上角标区 x∈[40,420],y∈[144,212]',
                                        }
                                    )
                    # 4b. Banners/year_badges/year_bars vs cards/excerpts/compare/quotes
                    for bd in s_badges:
                        bx0, by0, bx1, by1 = bd["box"]
                        bn = str(bd.get("label") or bd.get("kind") or "badge")
                        for pbox in s_panels + s_quotes:
                            px0, py0, px1, py1 = pbox["box"]
                            iw = min(px1, bx1) - max(px0, bx0)
                            ih = min(py1, by1) - max(py0, by0)
                            if iw >= 6 and ih >= 6:
                                pn = str(
                                    pbox.get("label") or pbox.get("kind") or "panel"
                                )
                                ckey = ("badge_overlap", pn, bn)
                                if ckey not in seen_st_conflicts:
                                    seen_st_conflicts.add(ckey)
                                    layout_issues.append(
                                        {
                                            "kind": "badge_overlap",
                                            "seconds": at,
                                            "text": f"{pn} / {bn}",
                                            "bounds": pbox["box"],
                                            "evidence": f'面板/气泡"{pn}"{[round(v) for v in pbox["box"]]}压住了角标"{bn}"{[round(v) for v in bd["box"]]}({round(iw)}×{round(ih)}px)！请右移或下移面板（避开左上角标与左下年代条）',
                                        }
                                    )
                        for cb in unique_cboxes:
                            px0, py0, px1, py1 = cb["box"]
                            iw = min(px1, bx1) - max(px0, bx0)
                            ih = min(py1, by1) - max(py0, by0)
                            if iw >= 6 and ih >= 6:
                                pn = str(cb.get("title") or "card")[:28]
                                ckey = ("badge_overlap", pn, bn)
                                if ckey not in seen_st_conflicts:
                                    seen_st_conflicts.add(ckey)
                                    layout_issues.append(
                                        {
                                            "kind": "badge_overlap",
                                            "seconds": at,
                                            "text": f"{pn} / {bn}",
                                            "bounds": cb["box"],
                                            "evidence": f'卡片"{pn}"压住了角标"{bn}"({round(iw)}×{round(ih)}px)！请移开卡片避让角标',
                                        }
                                    )
                    # 5. Quote vs Quote / Quote vs Panel
                    for qi in range(len(s_quotes)):
                        q1 = s_quotes[qi]
                        qx0, qy0, qx1, qy1 = q1["box"]
                        qn1 = str(q1.get("label") or "quote")
                        for qj in range(qi + 1, len(s_quotes)):
                            q2 = s_quotes[qj]
                            rx0, ry0, rx1, ry1 = q2["box"]
                            iw = min(qx1, rx1) - max(qx0, rx0)
                            ih = min(qy1, ry1) - max(qy0, ry0)
                            if iw >= 6 and ih >= 6:
                                qn2 = str(q2.get("label") or "quote")
                                ckey = ("actor_ui_overlap", qn1, qn2)
                                if ckey not in seen_st_conflicts:
                                    seen_st_conflicts.add(ckey)
                                    layout_issues.append(
                                        {
                                            "kind": "actor_ui_overlap",
                                            "seconds": at,
                                            "text": f"{qn1} / {qn2}",
                                            "bounds": q1["box"],
                                            "evidence": f'两个台词气泡"{qn1}"与"{qn2}"互相重叠({round(iw)}×{round(ih)}px)！请错开时间或缩短台词',
                                        }
                                    )
                        for pbox in s_panels:
                            px0, py0, px1, py1 = pbox["box"]
                            iw = min(qx1, px1) - max(qx0, px0)
                            ih = min(qy1, py1) - max(qy0, py0)
                            if iw >= 6 and ih >= 6:
                                pn = str(pbox.get("label") or "panel")
                                ckey = ("actor_ui_overlap", qn1, pn)
                                if ckey not in seen_st_conflicts:
                                    seen_st_conflicts.add(ckey)
                                    layout_issues.append(
                                        {
                                            "kind": "actor_ui_overlap",
                                            "seconds": at,
                                            "text": f"{qn1} / {pn}",
                                            "bounds": q1["box"],
                                            "evidence": f'台词气泡"{qn1}"压住了面板"{pn}"({round(iw)}×{round(ih)}px)！请错开时间或使用 layout:"left_panel"',
                                        }
                                    )
                    # 6. STEM & Humanities Diagram (A.axes / A.bars / A.grid / A.tree) vs Cards/Excerpts/Compare/Actors
                    for dg in s_diagrams:
                        dx0, dy0, dx1, dy1 = dg["box"]
                        dname = str(dg.get("label") or "diagram")
                        for ukind, ulabel, ubox in (
                            [
                                ("actor", str(a.get("label") or "actor"), a["box"])
                                for a in s_actors
                            ]
                            + [
                                (
                                    str(p.get("kind") or "panel"),
                                    str(p.get("label") or "panel"),
                                    p["box"],
                                )
                                for p in s_panels
                                if p.get("kind") in ("excerpt", "compare")
                            ]
                            + [
                                (
                                    "card",
                                    str(cb.get("title") or "card")[:28],
                                    cb["box"],
                                )
                                for cb in unique_cboxes
                            ]
                        ):
                            ux0, uy0, ux1, uy1 = ubox
                            iw = min(dx1, ux1) - max(dx0, ux0)
                            ih = min(dy1, uy1) - max(dy0, uy0)
                            if iw >= 14 and ih >= 14:
                                ckey = ("diagram_card_overlap", dname, ulabel)
                                if ckey not in seen_st_conflicts:
                                    seen_st_conflicts.add(ckey)
                                    layout_issues.append(
                                        {
                                            "kind": "diagram_card_overlap",
                                            "seconds": at,
                                            "text": f"{dname} / {ulabel}",
                                            "bounds": ubox,
                                            "evidence": f'{ukind}"{ulabel}"{[round(v) for v in ubox]}压住了图表{dname}{[round(v) for v in dg["box"]]}({round(iw)}×{round(ih)}px)！图表与卡片必须严格互斥分区',
                                        }
                                    )
                    # 7. Raw ctx / A.line / A.arrow strokes piercing an A.drama actor portrait head/torso! (RC-4)
                    raw_boxes = [
                        rb
                        for rb in (observed.get("frame_raw_boxes") or [])
                        if isinstance(rb, list) and len(rb) == 4
                    ]
                    if s_actors and raw_boxes:
                        for a1 in s_actors:
                            ax0, ay0, ax1, ay1 = a1["box"]
                            n1 = str(a1.get("label") or a1.get("id") or "actor")
                            # Core portrait head+torso zone (excludes bottom shadow/nameplate margin)
                            px0, py0 = ax0 + 8, ay0 + 6
                            px1, py1 = ax1 - 8, max(ay0 + 70, ay1 - 38)
                            hx0, hy0 = ax0 + 14, ay0 + 4
                            hx1, hy1 = ax1 - 14, min(py1, ay0 + 68)
                            head_hits = 0
                            worst_hit = None
                            worst_area = 0.0
                            for rb in raw_boxes:
                                rx0, ry0, rx1, ry1 = rb
                                # Ignore enclosing frames that strictly wrap the actor cleanly from outside
                                if (
                                    rx0 <= ax0 - 12
                                    and ry0 <= ay0 - 12
                                    and rx1 >= ax1 + 12
                                    and ry1 >= ay1 + 12
                                ):
                                    continue
                                iw = min(px1, rx1) - max(px0, rx0)
                                ih = min(py1, ry1) - max(py0, ry0)
                                if iw >= 14 and ih >= 14 and (iw * ih) >= 240:
                                    if iw * ih > worst_area:
                                        worst_area = iw * ih
                                        worst_hit = (rb, iw, ih)
                                hiw = min(hx1, rx1) - max(hx0, rx0)
                                hih = min(hy1, ry1) - max(hy0, ry0)
                                if hiw >= 6 and hih >= 6:
                                    head_hits += 1
                                    if worst_hit is None:
                                        worst_hit = (rb, max(hiw, 6), max(hih, 6))
                            if worst_hit is not None and (
                                worst_area >= 240 or head_hits >= 2
                            ):
                                ckey = ("actor_graphics_overlap", n1)
                                if ckey not in seen_st_conflicts:
                                    seen_st_conflicts.add(ckey)
                                    rb_hit, iw_h, ih_h = worst_hit
                                    layout_issues.append(
                                        {
                                            "kind": "actor_graphics_overlap",
                                            "seconds": at,
                                            "text": n1,
                                            "bounds": [round(v) for v in rb_hit],
                                            "evidence": f'手绘线条/道具/箭头直接叠穿在人物"{n1}"头部或躯干上({round(iw_h)}×{round(ih_h)}px)！严禁在 D.actor 坐标上叠画手绘道具、边框或箭头，请将道具移到人物外侧空白处或使用 D.action()',
                                        }
                                    )
                    # 8. Canvas hardcoded year badge drift vs shot.time_window metadata! (RC-7)
                    shot_tw = payload["shot"].get("time_window")
                    if (
                        isinstance(shot_tw, dict)
                        and str(shot_tw.get("mode") or "forward").lower()
                        not in ("synthesis", "recap")
                        and s_badges
                    ):
                        try:
                            tw_sy = int(float(shot_tw.get("start_year")))
                            tw_ey = int(
                                float(
                                    shot_tw.get("end_year")
                                    if shot_tw.get("end_year") is not None
                                    else tw_sy
                                )
                            )
                            tw_lo, tw_hi = (
                                min(tw_sy, tw_ey) - 3,
                                max(tw_sy, tw_ey) + 3,
                            )
                        except (TypeError, ValueError):
                            tw_lo = tw_hi = None
                        if tw_lo is not None:
                            for bd in s_badges:
                                blbl = str(bd.get("label") or "")
                                if not blbl:
                                    continue
                                parsed_yrs = []
                                for m in re.finditer(r"前\s*(\d{2,4})", blbl):
                                    parsed_yrs.append(-int(m.group(1)))
                                cleaned_blbl = re.sub(r"前\s*\d{2,4}", "", blbl)
                                for m in re.finditer(
                                    r"(?<!\d)(1[0-9]{3}|20[0-2][0-9])(?!\d)",
                                    cleaned_blbl,
                                ):
                                    parsed_yrs.append(int(m.group(1)))
                                if parsed_yrs and not any(
                                    tw_lo <= y <= tw_hi for y in parsed_yrs
                                ):
                                    ckey = ("canvas_date_drift", blbl)
                                    if ckey not in seen_st_conflicts:
                                        seen_st_conflicts.add(ckey)
                                        layout_issues.append(
                                            {
                                                "kind": "canvas_date_drift",
                                                "seconds": at,
                                                "text": blbl,
                                                "bounds": bd["box"],
                                                "evidence": f'画布角标年份"{blbl}"({parsed_yrs})与分镜 time_window({tw_sy}–{tw_ey})矛盾！请传 year:"auto"/banner:"auto" 或与 shot.time_window 保持完全一致',
                                            }
                                        )
                geometry_errors = check_geometry(geometry_requirements, observed)
                layout_issues.extend(geometry_errors)
                for requirement in geometry_requirements:
                    if requirement["when"][0] <= at < requirement["when"][1]:
                        relation_errors = [
                            e
                            for e in geometry_errors
                            if e["requirement_id"] == requirement["id"]
                        ]
                        relation_observations.append(
                            {
                                "id": requirement["id"],
                                "seconds": at,
                                "status": "unobserved"
                                if any(
                                    e["kind"] == "geometry_unobserved"
                                    for e in relation_errors
                                )
                                else "failed"
                                if relation_errors
                                else "passed",
                                **(
                                    {"evidence": relation_errors[0]["evidence"]}
                                    if relation_errors
                                    else {}
                                ),
                            }
                        )
                # The same live model is sampled during fades. Only visible-object checks need visible bindings.
                numeric = check_models(
                    internal_requirements, observed, require_visual=False
                )
                numeric.extend(check_models(visible_requirements, observed))
                relation_observations.extend(numeric)
                layout_issues.extend(model_issues(numeric))
                layout_issues.extend(
                    inspect_layout(
                        observed["labels"],
                        seconds=at,
                        standard=payload["aesthetic"],
                        include_collisions=not daily_readability,
                    )
                )
                scene_labels.append((at, observed["labels"]))
                if sample["underlay"] is not None:
                    underlays.append((at, sample["underlay"]))
                if sample["bands"] is not None:
                    band_samples = sample["bands"]
                    bands.append((at, band_samples["heading"]))
                    low_bands.append((at, band_samples["caption"]))
                placements.append((at, observed.get("checks") or []))
            if declared:
                for (t, shows), state in zip(declared, states):
                    state["key_frame"] = shows
                layout_issues.extend(
                    unsettled(declared, states, payload["shot"].get("captions", []))
                )
            from checks.composition import (
                subject_size,
                orphan_symbols,
                unknown_components,
            )

            # Composition evidence at the review moments: the main subject's drawn size, stray symbols, unknown components.
            layout_issues.extend(
                subject_size(
                    states,
                    required=bool(
                        (payload["aesthetic"].get("composition") or {}).get(
                            "subject_required"
                        )
                    ),
                )
            )
            layout_issues.extend(orphan_symbols(states))
            layout_issues.extend(unknown_components(states))
            from checks.composition import composition, composition_issues

            for st in states:
                st["composition"] = composition(st)
                st.pop("ink", None)  # measured from pixels; the raw map is not kept
            if (payload["aesthetic"].get("composition") or {}).get("subject_required"):
                from checks.composition import duplicate_labels

                layout_issues.extend(composition_issues(states))
                layout_issues.extend(
                    duplicate_labels(states)
                )  # runs started with the component library
            crossings = text_over_graphics(underlays)
            # Reuse key-frame primitives and cap diagnostic redraws for crowded shots.
            primitives = {
                state["seconds"]: state.get("primitives") or [] for state in states
            }
            for issue in sorted(crossings, key=lambda issue: -issue["worst"])[:6]:
                at = issue["worst_seconds"]
                if at not in primitives:
                    frame = page.evaluate("t=>window.__directorState(t,false,true)", at)
                    primitives[at] = frame.get("primitives") or []
                attribute_label_ink(issue, primitives[at])
            layout_issues.extend(crossings)
            layout_issues.extend(text_masks_graphics(underlays))
            layout_issues.extend(faint_text(scene_labels))
            layout_issues.extend(low_contrast(underlays))
            for issue in heading_band(bands) + caption_band(low_bands):
                scene = page.evaluate(
                    "t=>window.__sceneBands(t,true)", issue["seconds"]
                )
                attribute_band_ink(issue, scene)
                layout_issues.append(issue)
            layout_issues.extend(not_within(placements))
            # Motion strip: evenly spaced frames across the whole shot, so review also sees what happens between key frames.
            if not verify_only:
                motion_frames = page.evaluate(
                    "ts=>ts.map(t=>window.__directorFrame(t,true))", motion_times
                )
                for i, raw in enumerate(motion_frames):
                    (directory / f"motion-{i:02}.jpg").write_bytes(
                        base64.b64decode(raw)
                    )
        stage_fit = None
        if request.get("video"):
            fit_times = sorted(
                set(
                    list(times)
                    + list(motion_times)
                    + [round(max(0.05, float(payload["shot"]["duration"]) - 0.1), 3)]
                )
            )
            stage_fit = page.evaluate("ts=>window.__computeStageFit(ts)", fit_times)
            if stage_fit and stage_fit.get("applied"):
                # 重新导出带安全区等比适配的封面/关键帧与动态条，使缩略图与成片一致；
                # skip_checks=True 仅在最终编码阶段触发，只刷新首帧封面即可，避免多写 13 张中间图。
                if skip_checks:
                    if times:
                        (directory / "frame-00.jpg").write_bytes(
                            base64.b64decode(
                                page.evaluate(
                                    "t=>window.__directorFrame(t,true)", times[0]
                                )
                            )
                        )
                else:
                    for i, t in enumerate(times):
                        (directory / f"frame-{i:02}.jpg").write_bytes(
                            base64.b64decode(
                                page.evaluate("t=>window.__directorFrame(t,true)", t)
                            )
                        )
                    for i, t in enumerate(motion_times):
                        (directory / f"motion-{i:02}.jpg").write_bytes(
                            base64.b64decode(
                                page.evaluate("t=>window.__directorFrame(t,true)", t)
                            )
                        )
            fps = request.get("fps", 24)
            log = (directory / "encoder.log").open("w")
            enc = subprocess.Popen(
                [
                    request["ffmpeg"],
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-f",
                    "image2pipe",
                    "-framerate",
                    str(fps),
                    "-c:v",
                    "mjpeg",
                    "-i",
                    "-",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "18",
                    "-pix_fmt",
                    "yuv420p",
                    "-video_track_timescale",
                    "12288",
                    "-movflags",
                    "+faststart",
                    str(directory / "picture.mp4"),
                ],
                stdin=subprocess.PIPE,
                stderr=log,
            )
            total_frames = round(payload["shot"]["duration"] * fps)
            batch = 12
            for start_f in range(0, total_frames, batch):
                end_f = min(total_frames, start_f + batch)
                ts = [k / fps for k in range(start_f, end_f)]
                b64_list = page.evaluate(
                    "ts => ts.map(t => window.__directorFrame(t, true))", ts
                )
                for b64_img in b64_list:
                    enc.stdin.write(base64.b64decode(b64_img))
            enc.stdin.close()
            enc.wait(timeout=90)
            log.close()
            page.evaluate("()=>window.__setStageFit(null)")
            if enc.returncode:
                raise RuntimeError("encoder failed")
    finally:
        if enc and enc.poll() is None:
            enc.kill()
            enc.wait()
    result = {
        "deterministic": deterministic,
        "errors": list(errors),
        "states": states,
        "ink_summary": ink_summary,
        "actors_summary": list(shot_actors_map.values()) if not skip_checks else [],
        "relation_observations": relation_observations,
        "caption_checks": caption_checks,
        "layout_issues": layout_issues,
        "layout_adjustments": layout_adjustments,
        "stage_fit": stage_fit,
        "layout_samples": len(layout_times),
        "full_region_scan": bool(payload["shot"].get("strict_regions")),
        "region_frames": round(payload["shot"]["duration"] * request.get("fps", 24))
        if payload["shot"].get("strict_regions")
        else None,
        "key_frames": [{"seconds": t, "shows": s} for t, s in declared]
        if declared
        else None,
        "layout_scope": "4Hz sweep plus action boundaries: text/text collisions, safe areas, size, drawn edges under labels, long low-opacity text and low colour contrast against the drawn background. Continuous between-frame overlap and fills under text are not proven absent",
        "seconds": round(time.monotonic() - started, 2),
        "motion_times": motion_times,
        "pictures": [str(directory / f"frame-{i:02}.jpg") for i in range(len(times))]
        if (directory is not None and not verify_only)
        else [],
    }
    if directory is not None and not verify_only:
        (directory / "worker-result.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2)
        )
    return result


def _launch_warm_page(pw, html: str, errors: list):
    launch_env = dict(os.environ)
    extra_libs = launch_env.get("WESMARTFLOW_CHROMIUM_SYSLIBS", "").strip()
    if extra_libs:
        prev_ld = launch_env.get("LD_LIBRARY_PATH", "").strip()
        launch_env["LD_LIBRARY_PATH"] = (
            f"{prev_ld}:{extra_libs}" if prev_ld else extra_libs
        )
    browser = pw.chromium.launch(
        headless=True,
        env=launch_env,
        args=[
            "--no-sandbox",
            "--disable-gpu",
            "--disable-dev-shm-usage",
            "--force-color-profile=srgb",
        ],
    )
    context = browser.new_context(
        viewport={"width": 1280, "height": 720},
        device_scale_factor=1,
        service_workers="block",
    )
    context.route("**/*", lambda route: route.abort())
    page = context.new_page()
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.set_default_timeout(15000)
    page.set_content(html)
    return browser, context, page


def main():
    request = json.load(sys.stdin)
    html = _build_host_html()
    errors = []
    with sync_playwright() as pw:
        browser, _context, page = _launch_warm_page(pw, html, errors)
        try:
            result = _execute_request(page, request, errors)
        finally:
            browser.close()
    print(json.dumps(result, ensure_ascii=False))


def daemon_main():
    """Persistent JSON-lines daemon mode for high-throughput pooled verification & RLVR."""
    html = _build_host_html()
    errors = []
    max_jobs_per_page = 40
    jobs_on_page = 0
    with sync_playwright() as pw:
        browser, _context, page = _launch_warm_page(pw, html, errors)
        try:
            sys.stdout.write(json.dumps({"ready": True}) + "\n")
            sys.stdout.flush()
            for raw_line in sys.stdin:
                line = raw_line.strip()
                if not line:
                    continue
                if line == "__EXIT__":
                    break
                errors.clear()
                try:
                    req = json.loads(line)
                    res = _execute_request(page, req, errors)
                    sys.stdout.write(
                        json.dumps({"ok": True, "result": res}, ensure_ascii=False)
                        + "\n"
                    )
                    sys.stdout.flush()
                    jobs_on_page += 1
                    if errors or jobs_on_page >= max_jobs_per_page:
                        page.set_content(html)
                        jobs_on_page = 0
                except Exception as exc:
                    sys.stdout.write(
                        json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
                        + "\n"
                    )
                    sys.stdout.flush()
                    try:
                        page.set_content(html)
                        jobs_on_page = 0
                    except Exception:
                        break
        finally:
            browser.close()


if __name__ == "__main__":
    try:
        if "--daemon" in sys.argv:
            daemon_main()
        else:
            main()
    except Exception as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1)
