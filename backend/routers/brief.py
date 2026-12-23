"""每日资讯简报（Daily Brief）路由 —— 已停止生成，仅保留历史数据只读。

每日简报已与每日课程合并（见 routers/daily_courses.py）：不再按用户关键词搜索生成
资讯，避免消耗用户积分与未经审核的内容。旧客户端（如小程序）访问时只返回已缓存的
历史简报，不会触发任何生成。
"""

from fastapi import APIRouter, Depends

from dependencies import get_current_user
from services import DailyBriefService

router = APIRouter(prefix="/api/brief", tags=["brief"])

DEPRECATION_NOTE = "每日简报已升级为每日课程，不再生成新的资讯简报"


async def _today_cached(user_id: str) -> dict:
    from datetime import datetime, timezone

    today = datetime.now(timezone.utc).date().isoformat()
    data = await DailyBriefService().get_by_date(user_id, today)
    return {**data, "deprecated": True, "message": DEPRECATION_NOTE}


@router.get("")
async def get_brief(user_id: str = Depends(get_current_user)):
    """今日简报：只读缓存，不再生成。"""
    return await _today_cached(user_id)


@router.post("/regenerate")
async def regenerate_brief(user_id: str = Depends(get_current_user)):
    """已停用：不再重新生成，返回与 GET 相同的只读结果。"""
    return await _today_cached(user_id)


@router.get("/dates")
def get_brief_dates(user_id: str = Depends(get_current_user)):
    """获取所有有简报数据的日期列表。"""
    dates = DailyBriefService().get_dates_with_data(user_id)
    return {"dates": dates}


@router.get("/{date}")
async def get_brief_by_date(date: str, user_id: str = Depends(get_current_user)):
    """获取指定日期的简报（仅读缓存）。"""
    return await DailyBriefService().get_by_date(user_id, date)
