"""One finite repair schedule, shared by previews, reviewers and coordinators."""

DIAGNOSE = 2
RESTRUCTURE = 3
STOP = 4


def level(failures):
    return (
        4
        if failures >= STOP
        else 3
        if failures >= RESTRUCTURE
        else 2
        if failures >= DIAGNOSE
        else 1
    )


def instruction(failures):
    stage = level(failures)
    return {
        1: "局部修复：根据当前帧和测量定位问题，保持已正确关系。",
        2: "诊断：先对照当前帧、源码与上一版，确定反复失败的原因，再修改；不要重复猜坐标。",
        3: "结构重排：局部修复未收敛。保留教学关系，重分区域/标签归属与出场顺序，用 write_canvas.layout_plan 说明结构变化后实现；本次是停止前的一次重排机会。",
        4: "停止：诊断与结构重排机会均已用完，保留当前版本与问题，等待明确的新处理意见。",
    }[stage]
