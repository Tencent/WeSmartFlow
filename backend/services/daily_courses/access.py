"""已发布每日课程的只读访问判定。

每日课程归属系统保留用户 ``__system__``。课程发布后，所有登录用户都可以只读访问
对应的会话、工作区与课程文件（大纲 / PDF / 习题等）；草稿、未发布与已下架的课程
仍然只有系统自己能访问。写操作（续传、取消、发消息等）不受此放行影响。
"""

from __future__ import annotations

SYSTEM_USER_ID = "__system__"


def can_read_session(
    session_user_id: str | None, session_id: str | None, user_id: str
) -> bool:
    if session_user_id and session_user_id == user_id:
        return True
    if session_user_id != SYSTEM_USER_ID or not session_id:
        return False
    from .repo import is_public_session

    return is_public_session(session_id)


def can_read_document(
    doc_user_id: str | None, session_id: str | None, user_id: str
) -> bool:
    return can_read_session(doc_user_id, session_id, user_id)
