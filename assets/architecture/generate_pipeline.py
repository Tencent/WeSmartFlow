"""Generate the Code2Video pipeline diagram in the same sketch style as the
system architecture diagram produced by generate.py.

    python3 assets/architecture/generate_pipeline.py

Both languages share one layout, so the two READMEs stay in sync. The SVGs are
the editable source; the JPGs referenced by the READMEs are exported from them.
"""
import sys
from html import escape
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from generate import PALETTE  # noqa: E402

W, H = 1200, 1000
FONT = "'Chalkboard SE', 'Kaiti SC', KaiTi, cursive"


def text(parts, p, x, y, value, size=20, weight=400, color=None, extra=""):
    parts.append(
        f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" '
        f'fill="{color or p["ink"]}" {extra}>{escape(value)}</text>'
    )


def box(parts, p, x, y, w, h, fill=None, stroke=None):
    fill, stroke = fill or p["card"], stroke or p["line"]
    d = (f'M{x+12} {y+1} Q{x+w/2} {y-2} {x+w-12} {y+1} '
         f'Q{x+w+1} {y+1} {x+w-1} {y+14} L{x+w+1} {y+h-13} '
         f'Q{x+w} {y+h+1} {x+w-12} {y+h-1} '
         f'Q{x+w/2} {y+h+2} {x+12} {y+h} Q{x-1} {y+h} {x+1} {y+h-13} '
         f'L{x-1} {y+13} Q{x} {y} {x+12} {y+1} Z')
    parts.append(f'<path d="{d}" fill="{fill}" stroke="{stroke}" stroke-width="1.5"/>')


def wire(parts, p, d, dashed=False, both=False):
    attrs = (' stroke-dasharray="6 5"' if dashed else '') + (' marker-start="url(#arrow)"' if both else '')
    parts.append(f'<path d="{d}" fill="none" stroke="{p["wire"]}" stroke-width="1.8" '
                 f'stroke-linecap="round" stroke-linejoin="round" marker-end="url(#arrow)"{attrs}/>')


def render(language):
    p = PALETTE
    zh = language == "zh"
    pick = lambda cn, en: cn if zh else en
    parts = [f'''<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" role="img" aria-labelledby="title desc" xml:lang="{language}">
  <title id="title">{pick('每日课程讲解视频流水线', 'Daily-course explainer video pipeline')}</title>
  <desc id="desc">{pick('每日课程选题与知识卡片进入 Video Agent 队列；每一镜是一段可修改的 JavaScript / Canvas 源码，经 Chromium 逐帧渲染、确定性断言检查和双模型逐拍审片，审片不通过只退回被点名的那一镜；全镜过审后导出成片并由管理员审核发布。', 'Daily-course topics and knowledge cards enter the Video Agent queue. Each shot is an editable piece of JavaScript / Canvas source, rendered frame by frame in Chromium, checked by deterministic assertions and reviewed beat by beat by two model families. A failed review resends only the named shot; once all shots pass, the film is exported and released after admin review.')}</desc>
  <defs>
    <marker id="arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M1 1 L7 4 L1 7" fill="none" stroke="{p['wire']}" stroke-width="1.4" stroke-linecap="round" stroke-linejoin="round"/></marker>
    <pattern id="dots" width="24" height="24" patternUnits="userSpaceOnUse"><circle cx="2" cy="2" r="0.7" fill="{p['line']}" opacity="0.5"/></pattern>
  </defs>
  <rect width="{W}" height="{H}" rx="24" fill="{p['bg']}"/>
  <rect x="20" y="20" width="{W-40}" height="{H-40}" fill="url(#dots)"/>
  <g font-family="{FONT}">''']
    def t(x, y, v, s=20, w=400, c=None, e="", *, color=None):
        text(parts, p, x, y, v, s, w, color or c, e)
    b = lambda x, y, w, h, f=None, s=None: box(parts, p, x, y, w, h, f, s)
    a = lambda d, dashed=False, both=False: wire(parts, p, d, dashed, both)

    # Header: one small brand mark, one section label, no banners.
    t(48, 54, "WeSmartFlow", 22, 700)
    t(1152, 54, "CODE2VIDEO  ·  PIPELINE", 14, 600, p["muted"],
      'text-anchor="end" letter-spacing="2"')
    t(48, 108, pick("每一镜都是可修改的代码", "One shot, one piece of editable code"), 34, 700)
    t(48, 140, pick("每日课程视频流水线  ·  选题与事实卡 · 镜头源码 · 确定性渲染 · 审片与发布",
                    "Daily-course video pipeline  ·  fact cards · shot source · deterministic rendering · review and release"),
      18, color=p["muted"])
    t(48, 186, pick("01  输入与编剧", "01  INPUT & SCRIPT"), 16, 600, p["accent"])

    # 01 - inputs converge on the queue.
    entries = [
        (48, pick("每日课程选题", "Daily course topics"),
         pick("热榜选题 · 生成知识卡片", "Trending topics → cards"),
         "backend/services/daily_courses/"),
        (424, pick("研究与事实卡", "Research & fact cards"),
         pick("检索资料 · 科学 / 故事双审", "Sources · science / story"),
         "editorial / fact cards"),
        (800, pick("分镜节拍", "Timed storyboard"),
         pick("每镜拆成按时间排开的节拍", "Each shot split into beats"),
         "storyboard / timed beats"),
    ]
    for x, title, detail, path in entries:
        b(x, 208, 352, 120)
        t(x+22, 245, title, 23, 600)
        t(x+22, 276, detail, 18, color=p["muted"])
        t(x+22, 306, path, 15, color=p["accent"])
    a('M224 328 V348 H600 V370')
    a('M600 328 V370')
    a('M976 328 V348 H600 V370')
    b(48, 372, 1104, 56, p["soft"])
    t(72, 407, pick("Video Agent 队列", "Video Agent queue"), 22, 600)
    t(1128, 407, pick("逐个主题 · 失败跳过 · 断点续跑",
                      "One topic at a time · skip on failure · resume"),
      18, color=p["muted"], e='text-anchor="end"')
    a('M416 428 V458')

    # 02 - the shot loop. The dashed line is the only feedback path.
    b(48, 460, 1104, 320, p["core"], p["core"])
    t(72, 498, pick("02  逐镜制作", "02  SHOT PRODUCTION"), 26, 700, p["core_ink"])
    t(1128, 498, "backend/services/explainer_video/lab/director/", 16,
      color=p["core_muted"], e='text-anchor="end"')
    cards = [
        (pick("1  镜头源码", "1  Shot source"),
         pick("Agent 写 Canvas 源码", "Agent writes Canvas source"),
         pick("公式、箭头、数值都在代码里", "Formulas and arrows in code"),
         pick("visual_film / 可人工修改", "visual_film / editable source")),
        (pick("2  逐帧渲染", "2  Frame rendering"),
         pick("Chromium · Playwright", "Chromium · Playwright"),
         pick("文字与公式渲染成帧", "Text and formulas → frames"),
         pick("chromium / 关键帧", "chromium / key frames")),
        (pick("3  确定性检查", "3  Deterministic checks"),
         pick("碰撞 · 越界 · 几何断言", "Collisions · overflow · math"),
         pick("坐标与数值由程序核对", "Checked by code, not by eye"),
         pick("geometry / 版面断言", "geometry / layout asserts")),
        (pick("4  逐拍审片", "4  Per-shot review"),
         pick("双模型家族 + 美术审查", "Two judges + art review"),
         pick("只退回被点名的那一镜", "Only the named shot returns"),
         pick("review_film / 审片结论", "review_film / verdict")),
    ]
    for i, (title, line1, line2, path) in enumerate(cards):
        x = 72 + i * 268
        b(x, 520, 244, 150, p["core_card"], p["core_card"])
        t(x+14, 552, title, 20, 600, p["core_ink"])
        t(x+14, 582, line1, 15, color=p["core_muted"])
        t(x+14, 606, line2, 15, color=p["core_muted"])
        t(x+14, 640, path, 14, color=p["accent"])
        if i < 3:
            a(f'M{x+246} 596 H{x+266}')
    a('M998 670 V700 H194 V672', dashed=True)
    t(600, 726, pick("审片不通过只退回对应镜头：改源码 → 重渲 → 复审",
                     "Failed review resends only that shot: edit source → re-render → re-review"),
      17, color=p["core_muted"], e='text-anchor="middle"')
    t(72, 756, pick("剧本 · 镜头源码 · 审片意见 · 关键帧随任务落盘，可追到具体某一镜",
                    "Script, source, review findings and key frames are saved with each run"),
      17, color=p["core_muted"])
    a('M600 780 V796 H316 V810')

    # 03 - deterministic export, then a human decision.
    b(48, 812, 536, 140)
    t(72, 846, pick("03  整片与导出", "03  WHOLE FILM & EXPORT"), 22, 600)
    t(72, 878, pick("跨镜一致性审查 · 配乐 · 片头片尾",
                    "Cross-shot review · music · intro/outro"), 18, color=p["muted"])
    t(72, 904, pick("全镜过审后由代码确定性触发导出",
                    "Deterministic export once all shots pass"), 17, color=p["muted"])
    t(72, 932, "final.mp4 · review-package.json · quality.json", 15, color=p["accent"])
    a('M586 882 H604')
    b(608, 812, 544, 140)
    t(632, 846, pick("管理员审核与发布", "Admin review & release"), 22, 600)
    t(632, 878, pick("完整观看 · 逐镜放行或提意见",
                     "Watch the film · release shots or comment"), 18, color=p["muted"])
    t(632, 904, pick("通过后随当天每日课程发布",
                     "Approved films ship with the daily course"), 17, color=p["muted"])
    t(632, 932, "backend/routers/admin_daily_courses.py", 15, color=p["accent"])

    t(48, 980, pick("实线为主流程；虚线为审片回退，只重做被点名的那一镜。管理员放行后按当前源码直接渲染全部镜头。",
                    "Solid arrows: main flow. Dashed: review rework on the named shot only. After sign-off, every shot renders from its current source."),
      15, color=p["muted"])
    parts.append('  </g>\n</svg>\n')
    return '\n'.join(parts)


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    for language in ("zh", "en"):
        suffix = "" if language == "zh" else "-en"
        (root / f"code2video-pipeline{suffix}.svg").write_text(render(language), encoding="utf-8")
