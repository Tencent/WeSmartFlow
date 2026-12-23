"""历史用量的会话归属回填（按线索推断，结果标记为 ``session_inferred=1``）。

``usage_events.session_id`` 上线之前的记录没有会话归属。本模块用三类可核对的
线索为这些记录推断归属，让用户能回看以前某次聊天 / 沉浸式课程的消耗：

1. **聊天**：会话消息文件里的时间戳。``chat`` 场景的调用落在
   ``[首条消息 - 30 秒, 末条消息 + 5 分钟]`` 内，归属该会话。
2. **课程配图**：图片元数据（``immersive_<会话 id 前 8 位>_*.meta.json``）记录了
   生成时间与所属课程，与 ``image`` 调用按时间最近匹配（误差 ≤ 3 分钟）。
3. **课程生成**：课程相关调用（immersive / media / search 场景）会成簇出现。
   簇内的调用归属到“最近一次开始的课程”。同标题、3 分钟内重复创建的课程视为
   同一门课（重复点击），归到其中最早的会话。

只处理 ``session_id IS NULL`` 的记录，可重复执行；已有归属（精确值）永不被覆盖。
推断结果带 ``session_inferred=1``，界面会标注，不会冒充精确值。
"""

from __future__ import annotations

import bisect
import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

COURSE_PREFIX = "[AI课程]"
CHAT_BEFORE = timedelta(seconds=30)
CHAT_AFTER = timedelta(minutes=5)
IMAGE_MATCH = timedelta(minutes=3)
DUPLICATE_COURSE_WINDOW = timedelta(minutes=3)
BURST_GAP = timedelta(minutes=15)
COURSE_LEAD = timedelta(minutes=5)
COURSE_SCENES = ("immersive", "media", "search")


def _ts(value: str) -> datetime:
    dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _chat_window(sessions_dir: Path, session_id: str):
    try:
        messages = json.loads((sessions_dir / f"{session_id}.json").read_text("utf-8"))
        times = [_ts(m["created_at"]) for m in messages if m.get("created_at")]
    except Exception:  # pylint: disable=broad-except
        return None
    return (min(times) - CHAT_BEFORE, max(times) + CHAT_AFTER) if times else None


def _image_metas(images_dir: Path, by_prefix: Dict[str, Optional[str]]):
    """[(生成时间, 课程会话 id)]，按时间排序。元数据时间为服务器本地时间。"""
    metas = []
    for path in images_dir.glob("immersive_*.meta.json"):
        if path.name.endswith(".png.meta.json"):
            continue
        try:
            created = datetime.strptime(
                json.loads(path.read_text("utf-8"))["created_at"], "%Y-%m-%d %H:%M:%S"
            ).astimezone()  # naive → 本地时区
            sid = by_prefix.get(path.name.split("_")[1])
        except Exception:  # pylint: disable=broad-except
            continue
        if sid:
            metas.append((created.astimezone(timezone.utc), sid))
    metas.sort(key=lambda m: m[0])
    return metas


def infer_sessions(
    events: List[Dict[str, Any]],
    sessions: List[Dict[str, Any]],
    *,
    sessions_dir: Path,
    images_dir: Path,
) -> Dict[str, str]:
    """返回 ``{event_id: session_id}``。events 需含 id/created_at/scene/category。"""
    for e in events:
        e["_t"] = _ts(e["created_at"])
    for s in sessions:
        s["_t"] = _ts(s["created_at"])
    sessions = sorted(sessions, key=lambda s: s["_t"])
    courses = [s for s in sessions if (s["title"] or "").startswith(COURSE_PREFIX)]

    # 课程分组：同标题且 3 分钟内连续创建 → 同一门课
    groups: List[List[Dict[str, Any]]] = []
    for s in courses:
        last = groups[-1] if groups else None
        if (
            last
            and last[0]["title"] == s["title"]
            and s["_t"] - last[-1]["_t"] < DUPLICATE_COURSE_WINDOW
        ):
            last.append(s)
        else:
            groups.append([s])

    by_prefix: Dict[str, Optional[str]] = {}
    for s in courses:
        by_prefix[s["id"][:8]] = None if s["id"][:8] in by_prefix else s["id"]

    result: Dict[str, str] = {}

    # 1) 聊天：消息时间窗口
    chats = [s for s in sessions if s not in courses]
    windows = [(s["id"], _chat_window(sessions_dir, s["id"])) for s in chats]
    for e in events:
        if e["scene"] != "chat":
            continue
        hit = [sid for sid, w in windows if w and w[0] <= e["_t"] <= w[1]]
        if hit:
            result[e["id"]] = hit[-1]

    # 2) 课程配图：元数据时间最近匹配
    metas = _image_metas(images_dir, by_prefix)
    times = [m[0] for m in metas]
    for e in events:
        if e["category"] != "image" or e["id"] in result or not metas:
            continue
        i = bisect.bisect_left(times, e["_t"])
        near = [metas[j] for j in (i - 1, i) if 0 <= j < len(metas)]
        best = min(near, key=lambda m: abs((m[0] - e["_t"]).total_seconds()))
        if abs(best[0] - e["_t"]) <= IMAGE_MATCH:
            result[e["id"]] = best[1]

    # 3) 课程生成：成簇后归到最近开始的课程（同一门课的重复创建归到最早一个）
    rest = [e for e in events if e["scene"] in COURSE_SCENES and e["id"] not in result]
    bursts: List[List[Dict[str, Any]]] = []
    for e in rest:
        if bursts and e["_t"] - bursts[-1][-1]["_t"] <= BURST_GAP:
            bursts[-1].append(e)
        else:
            bursts.append([e])
    for burst in bursts:
        started = [
            g
            for g in groups
            if burst[0]["_t"] - COURSE_LEAD <= g[0]["_t"] <= burst[-1]["_t"]
        ]
        for e in burst:
            if e["scene"] == "search":  # 设置页“测试搜索”之类，不属于课程
                continue
            cand = [g for g in started if g[0]["_t"] - COURSE_LEAD <= e["_t"]]
            if cand:
                result[e["id"]] = cand[-1][0]["id"]
    return result


def backfill_usage_sessions(
    conn: sqlite3.Connection,
    *,
    sessions_dir: Path,
    images_dir: Path,
    dry_run: bool = False,
) -> Dict[str, Any]:
    """为所有用户回填历史用量的会话归属，返回统计。"""
    from migrate_credits import ensure_event_session_column

    ensure_event_session_column(conn)
    conn.row_factory = sqlite3.Row
    users = [
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT user_id FROM usage_events "
            "WHERE session_id IS NULL AND is_system = 0"
        )
    ]
    total = {"users": 0, "events": 0, "credits": 0, "unmatched_credits": 0}
    for user_id in users:
        events = [
            dict(r)
            for r in conn.execute(
                "SELECT id, created_at, scene, category, credits FROM usage_events "
                "WHERE user_id=? AND is_system=0 ORDER BY created_at",
                (user_id,),
            )
        ]
        pending = {e["id"] for e in events if True}
        already = {
            r[0]
            for r in conn.execute(
                "SELECT id FROM usage_events WHERE user_id=? AND session_id IS NOT NULL",
                (user_id,),
            )
        }
        pending -= already
        sessions = [
            dict(r)
            for r in conn.execute(
                "SELECT id, title, created_at FROM sessions WHERE user_id=?",
                (user_id,),
            )
        ]
        mapping = infer_sessions(
            [e for e in events if e["id"] in pending],
            sessions,
            sessions_dir=sessions_dir,
            images_dir=images_dir,
        )
        credits = {e["id"]: e["credits"] for e in events}
        total["users"] += 1
        total["events"] += len(mapping)
        total["credits"] += sum(credits[i] for i in mapping)
        total["unmatched_credits"] += sum(
            credits[i] for i in pending if i not in mapping
        )
        if mapping and not dry_run:
            conn.executemany(
                "UPDATE usage_events SET session_id=?, session_inferred=1 "
                "WHERE id=? AND session_id IS NULL",
                [(sid, eid) for eid, sid in mapping.items()],
            )
    if not dry_run:
        conn.commit()
    return total


def _main() -> int:
    import argparse
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    import config

    parser = argparse.ArgumentParser(description="回填历史用量的会话归属（推断）")
    parser.add_argument("--db", default=str(config.DB_PATH))
    parser.add_argument("--sessions-dir", default=str(config.SESSIONS_DIR))
    parser.add_argument(
        "--images-dir", default=str(config.DATA_DIR / "assets" / "images")
    )
    parser.add_argument("--dry-run", action="store_true", help="只统计，不写库")
    args = parser.parse_args()

    conn = sqlite3.connect(args.db)
    stats = backfill_usage_sessions(
        conn,
        sessions_dir=Path(args.sessions_dir),
        images_dir=Path(args.images_dir),
        dry_run=args.dry_run,
    )
    conn.close()
    verb = "将归属" if args.dry_run else "已归属"
    print(
        f"{verb} {stats['events']} 条记录（{stats['credits'] / 1e6:.2f} 元），"
        f"仍无法归属 {stats['unmatched_credits'] / 1e6:.2f} 元；涉及 {stats['users']} 位用户。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(_main())
