"""Self-contained key-frame review page for a finished film (images embedded)."""

import argparse
import base64
import html
import json
from pathlib import Path


def build(visual_folder, out=None):
    visual_folder = Path(visual_folder)
    package = json.loads(
        (visual_folder / "candidate" / "review-package.json").read_text()
    )
    out = Path(out or visual_folder / "candidate" / "key-frames.html")
    esc = html.escape
    cards = []
    for shot in package["shots"]:
        frames = "".join(
            f'<figure><img loading="lazy" alt="{esc(shot["shot_id"])} {f["film_seconds"]:.2f}s" src="data:image/jpeg;base64,{base64.b64encode((visual_folder / f["image"]).read_bytes()).decode()}">'
            f"<figcaption><b>{f['film_seconds']:.1f}s</b> · shot {f['seconds']:.1f}s"
            + (f"<br><i>{esc(f['key_frame'])}</i>" if f.get("key_frame") else "")
            + (f"<br>{esc(f['caption'][0])}" if f.get("caption") else "")
            + "</figcaption></figure>"
            for f in shot["frames"]
        )
        review = shot.get("review") or {}
        history = " → ".join(
            ("pass" if v["pass"] else "fail") for v in review.get("versions", [])
        )
        issues = "".join(
            f"<li>v{v['version']}: {esc(i)}</li>"
            for v in review.get("versions", [])
            for i in v.get("issues", [])
        )
        cards.append(
            f"<section><h2>{esc(shot['shot_id'])} <span>{shot['start']:.0f}–{shot['start'] + shot['duration']:.0f}s · review {esc(history) or 'n/a'} · {esc(str(review.get('reviewer_model') or ''))}</span></h2>"
            f"<p class=must>{esc(shot.get('must_see') or '')}</p><div class=grid>{frames}</div>"
            + (
                f"<details><summary>Earlier review issues</summary><ul>{issues}</ul></details>"
                if issues
                else ""
            )
            + "</section>"
        )
    intro = package.get("intro")
    if intro and (visual_folder / intro["still"]).exists():
        still = base64.b64encode((visual_folder / intro["still"]).read_bytes()).decode()
        cards.insert(
            0,
            f"<section><h2>Intro <span>0–{intro['duration']:.0f}s · Made by Wesmartflow · system-rendered</span></h2>"
            f'<div class=grid><figure><img alt="intro" src="data:image/jpeg;base64,{still}"><figcaption>{esc(intro.get("title") or "")}</figcaption></figure></div></section>',
        )
    if (
        intro
        and intro.get("outro_still")
        and (visual_folder / intro["outro_still"]).exists()
    ):
        still = base64.b64encode(
            (visual_folder / intro["outro_still"]).read_bytes()
        ).decode()
        cards.append(
            f"<section><h2>Outro <span>last {intro['outro_duration']:.0f}s · Thanks for watching · Let the knowledge flow · system-rendered</span></h2>"
            f'<div class=grid><figure><img alt="outro" src="data:image/jpeg;base64,{still}"></figure></div></section>'
        )
    publish = package.get("publish") or {}
    if publish.get("publishable") is False:
        items = "".join(
            f"<li><b>{esc(str(b.get('shot_id') or ''))}</b> [{esc(str(b.get('rule') or ''))}] {esc(b.get('evidence', ''))}</li>"
            for b in publish.get("blocking") or []
        )
        cards.insert(
            0,
            f"<section class=attention><h2>不可发布 <span>以下内容错误仍未解决，修好或明确放行后才能发布</span></h2><ul>{items}</ul></section>",
        )
    attention = package.get("admin_attention") or []
    if attention:
        items = "".join(
            f"<li><b>{esc(str(b.get('shot_id') or ''))}</b> {esc(b.get('evidence', ''))}</li>"
            for b in attention
        )
        cards.insert(
            0,
            f"<section class=attention><h2>Needs admin attention <span>open findings after {package.get('film_review_rounds')} whole-film review rounds</span></h2><ul>{items}</ul></section>",
        )
    title = package.get("title") or visual_folder.parent.name
    page = f"""<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Film Key Frames</title><style>
:root{{--bg:#f5f1e8;--card:#fffdf8;--ink:#203247;--mut:#657789;--line:#e3dccd}}
@media (prefers-color-scheme:dark){{:root:not([data-theme=light]){{--bg:#141a21;--card:#1b232c;--ink:#e6e1d6;--mut:#9aa7b4;--line:#2b3540}}}}
:root[data-theme=dark]{{--bg:#141a21;--card:#1b232c;--ink:#e6e1d6;--mut:#9aa7b4;--line:#2b3540}}
body{{margin:0;background:var(--bg);color:var(--ink);font:14px/1.5 -apple-system,"PingFang SC",sans-serif;padding:16px}}
h1{{font-size:22px;margin:0 0 4px}}header p{{color:var(--mut);margin:0 0 16px}}
section{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;margin:0 0 16px}}
h2{{font-size:16px;margin:0 0 4px}}h2 span{{font-weight:400;color:var(--mut);font-size:13px}}.must{{color:var(--mut);margin:0 0 10px}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(260px,1fr));gap:10px}}figure{{margin:0}}img{{width:100%;border-radius:6px;display:block}}
figcaption{{font-size:12px;color:var(--mut);margin-top:4px}}summary{{cursor:pointer;color:var(--mut)}}.attention{{border-color:#d66751}}</style>
<header><h1>{esc(title)}</h1><p>{package["duration"]}s · {len(package["shots"])} shots · film version {package.get("film_version")}</p></header>{"".join(cards)}</html>"""
    out.write_text(page)
    return out


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("visual_folder", type=Path)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    print(build(args.visual_folder, args.out))
