"""Branded opening (light streams assemble the Wesmartflow mark, "让知识看得见 · Ideas, made visible") and closing ("Thanks for watching · Let the knowledge flow") around every finished film.

System-rendered, not agent-drawn: the brand ident is fixed, and the topic is
shown with the film's own title, genre and central question over the richest
frame of the agent's hero shot. The outro mirrors it: paper wipes to the dark
brand ground, the logo assembles, "Thanks for watching" and the tagline. The
reviewed film is kept unchanged as body.mp4; film.mp4 = intro + body + outro,
and subtitles/key-frame times are shifted by the intro.
"""

from __future__ import annotations

import base64
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
from PIL import Image

from .... import VideoError, ffmpeg as ff
from ....common import _save, file_digest

FPS = 24
DURATION = 9.2  # intro: ident ~3.5 s (light streams assemble the mark), the wordmark holds ~1.9 s, then the title
# card holds ~4.5 s. At 7.0 s the card was fully readable for only 2.4 s (11-08: "都没看清就过去了").
OUTRO = 7.0  # outro: paper wipes to the brand ground, the mark assembles, thanks + tagline hold. At 5.0 s the
# tagline was up for under 2 s before the fade (11-08: asked for a longer closing hold).
WIDTH, HEIGHT = 1280, 720
PAPER = (0xF5, 0xF1, 0xE8)
GENRE_LABELS = {
    "math": "数学 · MATHEMATICS",
    "physics": "物理 · PHYSICS",
    "chemistry": "化学 · CHEMISTRY",
    "biology": "生物 · BIOLOGY",
    "earth_space": "地球与宇宙 · EARTH & SPACE",
    "daily_life": "生活 · EVERYDAY LIFE",
    "history": "历史 · HISTORY",
    "literature": "文学 · LITERATURE",
    "philosophy": "哲学 · PHILOSOPHY",
    "other": "知识 · EXPLAINER",
}

PAGE = r"""<!doctype html><meta charset="utf-8"><style>body{margin:0;background:#0c1622}canvas{display:block}</style>
<canvas id="c" width="1280" height="720"></canvas><script>
const W=1280,H=720,c=document.getElementById("c"),x=c.getContext("2d");
const PAPER="#F5F1E8",INK="#203247",MUTED="#657789",NAVY="#0c1622",BLUE="#2E78BB";
const SANS='"PingFang SC","Noto Sans CJK SC","Helvetica Neue",sans-serif',SERIF='"Songti SC","Noto Serif CJK SC",Georgia,serif';
const clamp=(v,a=0,b=1)=>Math.max(a,Math.min(b,v)),ease=q=>{q=clamp(q);return 1-Math.pow(1-q,3)};
const back=q=>{q=clamp(q);const s=1.7;return 1+(s+1)*Math.pow(q-1,3)+s*Math.pow(q-1,2)};
const ramp=(t,a,b)=>clamp((t-a)/(b-a));
const NODES=[[60,59,25],[60,16,9],[25,34,8],[96,37,9],[20,72,9],[46,91,8],[48,108,8],[102,84,9],[78,107,8],[106,60,5]];
const EDGES=[[[25,34],[60,16],[96,37]],[[25,34],[20,72],[46,91],[48,108]],[[60,16],[62,38]],[[64,59],[102,84],[78,107],[73,82],[64,59]]];
let D,hero=null;
function grad(s){const g=x.createLinearGradient(0,0,120*s,120*s);g.addColorStop(0,"#00d9e1");g.addColorStop(.55,"#008aff");g.addColorStop(1,"#173bff");return g}
function logo(t,cx,cy,s,alpha){
 x.save();x.globalAlpha=alpha;x.translate(cx-60*s,cy-60*s);
 const g=grad(s);x.strokeStyle=g;x.fillStyle=g;x.lineWidth=5*s;x.lineCap="round";x.lineJoin="round";
 const draw=ease(ramp(t,.25,1.05));
 for(const path of EDGES){let total=0;for(let i=1;i<path.length;i++)total+=Math.hypot(path[i][0]-path[i-1][0],path[i][1]-path[i-1][1]);
  let left=total*draw;x.beginPath();x.moveTo(path[0][0]*s,path[0][1]*s);
  for(let i=1;i<path.length&&left>0;i++){const [a,b]=path[i-1],[p,q]=path[i],L=Math.hypot(p-a,q-b),f=Math.min(1,left/L);x.lineTo((a+(p-a)*f)*s,(b+(q-b)*f)*s);left-=L}
  x.stroke()}
 NODES.forEach(([nx,ny,r],i)=>{const k=back(ramp(t,.05+i*.07,.45+i*.07));if(k<=0)return;
  x.save();x.shadowColor="rgba(0,170,255,.55)";x.shadowBlur=18*s*k;x.beginPath();x.arc(nx*s,ny*s,r*s*k,0,Math.PI*2);x.fill();x.restore()});
 x.restore()}
function titleLines(text,font,max){
 x.font=font;if(x.measureText(text).width<=max)return [text];
 // Prefer breaking after punctuation (：，— ?) over breaking inside a word.
 const m=text.match(/^(.+?[：:，,—？?])(.+)$/);
 if(m&&x.measureText(m[1]).width<=max&&x.measureText(m[2]).width<=max)return [m[1],m[2]];
 return wrap(text,font,max).slice(0,3)}
function wrap(text,font,max){x.font=font;const out=[];let line="";for(const ch of Array.from(text)){const cand=line+ch;if(line&&x.measureText(cand).width>max){out.push(line);line=ch}else line=cand}if(line)out.push(line);return out}
// Intro ident: streams of light flow in and assemble the network logo.
function assemble(t,cx,cy,sc){
 x.save();x.translate(cx-60*sc,cy-60*sc);const g=grad(sc);
 // Decorative streams that pass through and dissolve into the centre.
 for(let k=0;k<14;k++){const a0=.05+k*.06,u=ramp(t,a0,a0+1.0);if(u<=0||u>=1)continue;
  const sy=(k*53%120)-30,px=-520+(60+520)*ease(u),py=sy+(60-sy)*ease(u)+22*Math.sin(u*7+k)*(1-u);
  x.globalAlpha=.35*(1-u);x.fillStyle="#5fc8ff";x.beginPath();x.arc(px*sc,py*sc,2.2*sc,0,Math.PI*2);x.fill()}
 // One stream per node, landing in turn.
 NODES.forEach(([nx,ny,r],i)=>{const arrive=.7+i*.07,u=ramp(t,arrive-.75,arrive);
  const sx=-480,sy=ny+((i%2)?-90:90)*(1+i%3*.4);
  const at=q=>{const e=ease(q);return [sx+(nx-sx)*e,sy+(ny-sy)*e+30*Math.sin(q*5+i)*(1-q)]};
  if(u>0&&u<1){for(let k=0;k<9;k++){const q=Math.max(0,u-k*.035),[px,py]=at(q);
    x.globalAlpha=(1-k/9)*.9;x.fillStyle=g;x.beginPath();x.arc(px*sc,py*sc,Math.max(1,(3.4-k*.3))*sc,0,Math.PI*2);x.fill()}}
  const pop=back(ramp(t,arrive-.05,arrive+.3));
  if(pop>0){x.globalAlpha=1;x.save();x.shadowColor="rgba(0,170,255,.6)";x.shadowBlur=20*sc*pop;x.fillStyle=g;x.beginPath();x.arc(nx*sc,ny*sc,r*sc*pop,0,Math.PI*2);x.fill();x.restore()}});
 // Connections draw once the nodes are in place.
 const draw=ease(ramp(t,1.15,1.75));x.globalAlpha=1;x.strokeStyle=g;x.lineWidth=5*sc;x.lineCap="round";x.lineJoin="round";
 for(const path of EDGES){let total=0;for(let i=1;i<path.length;i++)total+=Math.hypot(path[i][0]-path[i-1][0],path[i][1]-path[i-1][1]);
  let left=total*draw;x.beginPath();x.moveTo(path[0][0]*sc,path[0][1]*sc);
  for(let i=1;i<path.length&&left>0;i++){const [a,b]=path[i-1],[p,q]=path[i],L=Math.hypot(p-a,q-b),f=Math.min(1,left/L);x.lineTo((a+(p-a)*f)*sc,(b+(q-b)*f)*sc);left-=L}
  if(draw>0)x.stroke()}
 x.restore()}
function paint(t){
 x.setTransform(1,0,0,1,0,0);x.globalAlpha=1;x.fillStyle=NAVY;x.fillRect(0,0,W,H);
 // Soft light behind the mark.
 const glow=ramp(t,.6,1.8)*(1-ramp(t,2.9,3.4));if(glow>0){const gg=x.createRadialGradient(W/2-150,H/2-20,0,W/2-150,H/2-20,420);
  gg.addColorStop(0,"rgba(0,140,255,"+(.18*glow)+")");gg.addColorStop(1,"rgba(0,140,255,0)");x.fillStyle=gg;x.fillRect(0,0,W,H)}
 // Paper wipe from the mark, then the title card on paper.
 const end=(D&&D.duration)||9.2,f0=end-.55,f1=end-.05;
 const wipe=ease(ramp(t,3.4,4.1));
 if(wipe>0){x.save();x.beginPath();x.arc(W/2-150,H/2-20,wipe*Math.hypot(W,H)*.9,0,Math.PI*2);x.fillStyle=PAPER;x.fill();x.restore()}
 const move=ease(ramp(t,3.5,4.1)),fade=1-ramp(t,f0,f1);
 const cx=W/2-190,cy=H/2-20;
 if(t<1.8)assemble(t,cx,cy,1.25);
 else{const s=1.25-0.85*move,lx=cx+(84-cx)*move,ly=cy+(70-cy)*move;logo(10,lx,ly,s,fade)}
 x.save();x.textBaseline="middle";x.textAlign="left";
 if(move<1){const keep=1-ramp(t,3.35,3.65);
  // Wordmark revealed left to right, then a light sweep passes over it.
  const reveal=ease(ramp(t,1.45,2.1)),tx=cx+100;
  // The sweep is a moving band in the glyphs' own fill, so only the letters light up.
  const sw=ramp(t,2.0,2.8),band=tx-160+700*sw,fill=x.createLinearGradient(band-90,0,band+90,0);
  fill.addColorStop(0,"#ffffff");fill.addColorStop(.5,sw>0&&sw<1?"#7fe3ff":"#ffffff");fill.addColorStop(1,"#ffffff");
  x.save();x.beginPath();x.rect(tx-10,cy-60,520*reveal+10,80);x.clip();x.globalAlpha=keep;x.fillStyle=fill;x.font="700 66px "+SANS;x.fillText("Wesmartflow",tx,cy-18);
  x.restore();
  const tag=ease(ramp(t,1.95,2.45));x.globalAlpha=tag*keep;x.fillStyle="#9fd6ff";x.font="400 22px "+SANS;x.fillText("让知识看得见 · Ideas, made visible",tx+4,cy+40)}
 x.globalAlpha=move*fade;x.fillStyle=MUTED;x.font="600 16px "+SANS;x.textAlign="left";x.fillText("Wesmartflow",124,70);x.restore();
 // Topic card: genre, title, question, hero frame.
 const card=ease(ramp(t,3.8,4.55));
 if(card>0){
  x.save();x.globalAlpha=card*fade;
  if(hero){const w=620,h=279,hx=W-w-64+60*(1-card),hy=(H-h)/2+20,z=1+.06*ramp(t,3.8,end);
   x.save();x.shadowColor="rgba(32,50,71,.22)";x.shadowBlur=36;x.shadowOffsetY=12;x.fillStyle="#fff";x.fillRect(hx,hy,w,h);x.restore();
   // Only the drawing area of the film frame (above the subtitle band), slowly pushed in.
   const sw=1280/z,sh=575/z;x.save();x.beginPath();x.rect(hx,hy,w,h);x.clip();x.drawImage(hero,(1280-sw)/2,(575-sh)/2,sw,sh,hx,hy,w,h);x.restore();
   x.strokeStyle="rgba(32,50,71,.12)";x.lineWidth=1;x.strokeRect(hx+.5,hy+.5,w-1,h-1)}
  const left=84,maxW=hero?480:W-168,dy=24*(1-card);
  x.textBaseline="alphabetic";x.textAlign="left";
  x.font="600 15px "+SANS;const tag=D.genre;const tw=x.measureText(tag).width+28;
  x.fillStyle="rgba(46,120,187,.12)";x.beginPath();x.roundRect(left,236+dy,tw,30,15);x.fill();x.fillStyle=BLUE;x.fillText(tag,left+14,256+dy);
  const titleFont="700 44px "+SERIF,lines=titleLines(D.title,titleFont,maxW);
  x.font=titleFont;x.fillStyle=INK;lines.forEach((l,i)=>x.fillText(l,left,322+i*60+dy));
  const qy=322+lines.length*60+12;
  if(D.question){const qf="400 20px "+SANS,q=wrap(D.question,qf,maxW).slice(0,3);x.font=qf;x.fillStyle=MUTED;
   const qa=ramp(t,4.2,4.8);x.globalAlpha=card*fade*qa;q.forEach((l,i)=>x.fillText(l,left,qy+i*30+dy))}
  x.restore()}
 // Fade to the film's paper background.
 const out=ramp(t,f0,f1);if(out>0){x.save();x.globalAlpha=out;x.fillStyle=PAPER;x.fillRect(0,0,W,H);x.restore()}
}
// Outro: the mirror of the intro, from the film's paper to the dark brand ground.
function outro(t){
 x.setTransform(1,0,0,1,0,0);x.globalAlpha=1;x.fillStyle=PAPER;x.fillRect(0,0,W,H);
 const cx=W/2-200,cy=H/2+4,wipe=ease(ramp(t,.1,1.2));
 if(wipe>0){x.save();x.beginPath();x.arc(cx+60,cy,wipe*Math.hypot(W,H),0,Math.PI*2);x.fillStyle=NAVY;x.fill();x.restore()}
 const dur=(D&&D.duration)||7.0,fo0=dur-.6,fo1=dur-.05;
 const end=1-ramp(t,fo0,fo1);
 logo(t-.7,cx,cy,1.25,end);
 x.save();x.textBaseline="middle";x.textAlign="left";
 x.globalAlpha=ease(ramp(t,1.0,1.5))*end;x.fillStyle="#9fd6ff";x.font="500 21px "+SANS;x.fillText("感谢观看 · Thanks for watching",cx+100,cy-62);
 const word=ease(ramp(t,1.3,1.8));x.globalAlpha=word*end;x.fillStyle="#ffffff";x.font="700 62px "+SANS;x.fillText("Wesmartflow",cx+96+12*(1-word),cy-8);
 const tag=ease(ramp(t,1.9,2.5));x.globalAlpha=tag*end;
 const g=x.createLinearGradient(cx+100,0,cx+460,0);g.addColorStop(0,"#00d9e1");g.addColorStop(1,"#5aa9ff");
 x.fillStyle=g;x.font="italic 500 27px "+SANS;x.fillText("Let the knowledge flow",cx+100,cy+50);
 // A flowing line under the tagline.
 const flow=ease(ramp(t,2.1,3.3));if(flow>0){x.strokeStyle=g;x.lineWidth=2.5;x.lineCap="round";x.beginPath();
  for(let i=0;i<=80;i++){const q=i/80*flow,px=cx+100+q*330,py=cy+82+4*Math.sin(q*12-t*3);i?x.lineTo(px,py):x.moveTo(px,py)}x.stroke()}
 x.restore();
 const out=ramp(t,fo0,fo1);if(out>0){x.save();x.globalAlpha=out;x.fillStyle=NAVY;x.fillRect(0,0,W,H);x.restore()}
}
window.setup=async d=>{D=d;if(d.hero){hero=new Image();hero.src=d.hero;await hero.decode()}await document.fonts.ready};
window.frame=t=>{(D.mode==="outro"?outro:paint)(t);return c.toDataURL("image/jpeg",.94).split(",")[1]};
</script>"""


def richest_frame(visual_folder, story, session_state):
    """The agent's hero shot frame with the most drawn content (no subtitles)."""
    previews = session_state.get("previews", {})
    order = [story.get("hero_shot_id")] + [s["id"] for s in story["shots"]]
    for sid in order:
        p = previews.get(sid or "")
        if not p:
            continue
        best, score = None, -1.0
        for i, _ in enumerate(p["worker"]["states"]):
            path = Path(p["directory"]) / f"visual-{i:02}.jpg"
            if not path.exists():
                continue
            a = np.asarray(Image.open(path).convert("RGB"), dtype=float)[:575]
            ink = float(
                np.mean(np.abs(a - np.array(PAPER, dtype=float)).sum(axis=2) > 60)
            )
            if ink > score:
                best, score = path, ink
        if best:
            return best
    return None


RISING = ((0.75, 523.25), (1.0, 659.25), (1.3, 783.99), (2.2, 1046.5))
FALLING = ((1.3, 1046.5), (1.65, 783.99), (2.0, 659.25), (2.6, 523.25))


def soundtrack(path, seconds=DURATION, rate=48000, notes=RISING):
    """Short original ident: soft pad plus a three-note pluck (rising in, falling out), fading out."""
    t = np.arange(round(seconds * rate)) / rate
    pad = sum(np.sin(2 * np.pi * f * t) for f in (130.81, 196.0, 329.63)) / 3
    pad *= np.minimum(1, t / 0.8) * np.clip((seconds - t) / 1.2, 0, 1) * 0.05
    out = np.stack([pad, pad], axis=1)
    for k, (at, f) in enumerate(notes):
        n = round(1.6 * rate)
        start = round(at * rate)
        u = np.arange(min(n, len(t) - start)) / rate
        tone = (
            (np.sin(2 * np.pi * f * u) + 0.15 * np.sin(4 * np.pi * f * u))
            * np.exp(-3.2 * u)
            * np.minimum(1, u / 0.01)
            * 0.07
        )
        pan = (-0.3, 0.3, 0, 0)[k]
        out[start : start + len(u), 0] += tone * (1 - pan)
        out[start : start + len(u), 1] += tone * (1 + pan)
    with wave.open(str(path), "wb") as stream:
        stream.setparams((2, 2, rate, 0, "NONE", "not compressed"))
        stream.writeframes(
            np.round(np.clip(out, -0.9, 0.9) * 32767).astype("<i2").tobytes()
        )


def _outro_cache_dir() -> Path:
    """Global cache directory for the 100%-static outro picture & still frame."""
    key = hashlib.sha256(
        f"{PAGE}|{OUTRO}|{WIDTH}|{HEIGHT}|{FPS}".encode("utf-8")
    ).hexdigest()[:12]
    repo_cache = Path(__file__).resolve().parents[6] / ".cache" / "brand-ident"
    for base in (repo_cache, Path(tempfile.gettempdir()) / "wesmartflow-brand-ident"):
        try:
            target = base / f"outro-{key}"
            target.mkdir(parents=True, exist_ok=True)
            return target
        except OSError:
            continue
    return Path(tempfile.gettempdir())


def _probe_stream_signature(video_path: Path) -> tuple | None:
    """Return a normalized (video_spec, audio_spec) tuple for lossless concat compatibility."""
    try:
        res = subprocess.run(
            [
                ff.ffprobe_exe(),
                "-v",
                "error",
                "-show_entries",
                "stream=codec_type,codec_name,width,height,pix_fmt,r_frame_rate,time_base,sample_rate,channels",
                "-of",
                "json",
                str(video_path),
            ],
            capture_output=True,
            text=True,
            check=True,
            timeout=15,
        )
        streams = json.loads(res.stdout).get("streams") or []
    except Exception:  # pylint: disable=broad-except
        return None
    v = next((s for s in streams if s.get("codec_type") == "video"), None)
    a = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v or not a:
        return None
    return (
        (
            v.get("codec_name"),
            v.get("width"),
            v.get("height"),
            v.get("pix_fmt"),
            v.get("r_frame_rate"),
            v.get("time_base"),
        ),
        (
            a.get("codec_name"),
            str(a.get("sample_rate")),
            int(a.get("channels") or 0),
        ),
    )


def _can_lossless_concat(paths: list[Path]) -> bool:
    sigs = [_probe_stream_signature(p) for p in paths]
    if any(s is None for s in sigs):
        return False
    first = sigs[0]
    if first[0][0] != "h264" or first[1][0] != "aac":
        return False
    return all(s == first for s in sigs[1:])


def _render_picture_mp4(
    picture: Path, still: Path, data: dict, seconds: float, mode: str
) -> None:
    from playwright.sync_api import sync_playwright

    log = picture.with_name(f"{mode}-encoder.log").open("w")
    enc = subprocess.Popen(
        [
            ff.ffmpeg_exe(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "image2pipe",
            "-framerate",
            str(FPS),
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
            str(picture),
        ],
        stdin=subprocess.PIPE,
        stderr=log,
    )
    launch_args = [
        "--no-sandbox",
        "--disable-gpu",
        "--disable-dev-shm-usage",
        "--force-color-profile=srgb",
    ]
    still_idx = round((4.2 if mode == "outro" else 6.0) * FPS)
    total_frames = round(seconds * FPS)
    batch = 12
    try:
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True, args=launch_args)
            try:
                page = browser.new_page(
                    viewport={"width": WIDTH, "height": HEIGHT}, device_scale_factor=1
                )
                errors = []
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.set_content(PAGE)
                page.evaluate("d=>window.setup(d)", data)
                if errors:
                    raise VideoError("intro page error: " + errors[0][:300])
                for start_i in range(0, total_frames, batch):
                    end_i = min(total_frames, start_i + batch)
                    ts = [i / FPS for i in range(start_i, end_i)]
                    frames = page.evaluate("ts=>ts.map(t=>window.frame(t))", ts)
                    for offset, b64 in enumerate(frames):
                        idx = start_i + offset
                        raw = base64.b64decode(b64)
                        enc.stdin.write(raw)
                        if idx == still_idx:
                            still.write_bytes(raw)
            finally:
                browser.close()
        enc.stdin.close()
        enc.wait(timeout=60)
    finally:
        log.close()
        if enc.poll() is None:
            enc.kill()
            enc.wait()
    if enc.returncode:
        raise VideoError(f"{mode} encoder failed")


def render(directory, *, title, genre, question, hero=None, mode="intro"):
    """Render intro.mp4 or outro.mp4 (picture + sound) and a still for the review page."""
    seconds = OUTRO if mode == "outro" else DURATION

    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    picture = directory / f"{mode}-picture.mp4"
    still = directory / f"{mode}-frame.jpg"

    if mode == "outro":
        cache_dir = _outro_cache_dir()
        cached_pic = cache_dir / "outro-picture.mp4"
        cached_still = cache_dir / "outro-frame.jpg"
        if (
            cached_pic.is_file()
            and cached_pic.stat().st_size > 10_000
            and cached_still.is_file()
        ):
            shutil.copyfile(cached_pic, picture)
            shutil.copyfile(cached_still, still)
        else:
            data = {
                "title": "",
                "genre": "",
                "question": "",
                "hero": None,
                "mode": "outro",
                "duration": seconds,
            }
            _render_picture_mp4(picture, still, data, seconds, mode="outro")
            try:
                tmp_pic = cache_dir / f".outro-picture.{os.getpid()}.mp4"
                tmp_still = cache_dir / f".outro-frame.{os.getpid()}.jpg"
                shutil.copyfile(picture, tmp_pic)
                shutil.copyfile(still, tmp_still)
                os.replace(tmp_pic, cached_pic)
                os.replace(tmp_still, cached_still)
            except OSError:
                pass
    else:
        data = {
            "title": title,
            "genre": GENRE_LABELS.get(genre or "other", GENRE_LABELS["other"]),
            "question": question or "",
            "hero": (
                "data:image/jpeg;base64,"
                + base64.b64encode(Path(hero).read_bytes()).decode()
            )
            if hero
            else None,
            "mode": mode,
            "duration": seconds,
        }
        _render_picture_mp4(picture, still, data, seconds, mode=mode)
    chosen = (
        directory.parent / "sound-score.json"
    )  # the film's score (candidate/sound-score.json): same key as the body
    if chosen.exists():
        from ..sound import synth

        synth.write_wav(
            directory / f"{mode}-sound.wav",
            synth.render_ident(json.loads(chosen.read_text())["score"], seconds, mode),
        )
    else:
        soundtrack(
            directory / f"{mode}-sound.wav",
            seconds,
            notes=FALLING if mode == "outro" else RISING,
        )
    movie = directory / f"{mode}.mp4"
    ff.run(
        [
            "-i",
            str(picture),
            "-i",
            str(directory / f"{mode}-sound.wav"),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-t",
            str(seconds),
            str(movie),
        ]
    )
    return movie


def attach(candidate, story, *, genre=None, hero=None):
    from ..robust.fsutil import move, remove

    """film.mp4 := intro + reviewed body + outro; idempotent (re-attaching uses body.mp4)."""
    candidate = Path(candidate)
    film = candidate / "film.mp4"
    body = candidate / "body.mp4"
    meta_path = candidate / "intro.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {}
    attached = bool(
        meta.get("film_sha256")
        and film.exists()
        and body.exists()
        and file_digest(film) == meta["film_sha256"]
    )
    if not attached:
        if film.exists():
            move(film, body)  # a fresh export: the film is the reviewed body
        elif not body.exists():
            raise VideoError("no exported film to attach the intro to")
    question = (story.get("narrative_design") or {}).get(
        "central_question"
    ) or story.get("logline")
    combined = candidate / "film-with-intro.mp4"
    try:
        intro = render(
            candidate / "intro",
            title=story["title"],
            genre=genre,
            question=question,
            hero=hero,
        )
        closing = render(
            candidate / "intro",
            title=story["title"],
            genre=genre,
            question=question,
            mode="outro",
        )
        lossless_ok = False
        if _can_lossless_concat([intro, body, closing]):
            concat_list = candidate / "intro-concat.txt"
            concat_list.write_text(
                "\n".join(
                    f"file '{str(p.resolve()).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'"
                    for p in (intro, body, closing)
                )
                + "\n",
                encoding="utf-8",
            )
            try:
                ff.run(
                    [
                        "-f",
                        "concat",
                        "-safe",
                        "0",
                        "-i",
                        str(concat_list),
                        "-c",
                        "copy",
                        "-movflags",
                        "+faststart",
                        str(combined),
                    ]
                )
                lossless_ok = combined.is_file() and combined.stat().st_size > 10_000
            except Exception:  # pylint: disable=broad-except
                lossless_ok = False
        if not lossless_ok:
            ff.run(
                [
                    "-i",
                    str(intro),
                    "-i",
                    str(body),
                    "-i",
                    str(closing),
                    "-filter_complex",
                    "[0:v][0:a][1:v][1:a][2:v][2:a]concat=n=3:v=1:a=1[v][a]",
                    "-map",
                    "[v]",
                    "-map",
                    "[a]",
                    "-c:v",
                    "libx264",
                    "-preset",
                    "fast",
                    "-crf",
                    "18",
                    "-pix_fmt",
                    "yuv420p",
                    "-r",
                    str(FPS),
                    "-c:a",
                    "aac",
                    "-b:a",
                    "160k",
                    "-ar",
                    "48000",
                    "-movflags",
                    "+faststart",
                    str(combined),
                ]
            )
        move(combined, film)
    except Exception:
        # Never leave the candidate without a playable film.
        if not film.exists() or not attached:
            shutil.copyfile(body, film)
            remove(meta_path, empty=b"{}")
        raise
    probe = subprocess.run(
        [
            ff.ffprobe_exe(),
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "json",
            str(film),
        ],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    total = float(json.loads(probe.stdout)["format"]["duration"])
    expected = DURATION + sum(s["duration"] for s in story["shots"]) + OUTRO
    if abs(total - expected) > 0.2:
        raise VideoError(
            f"film with intro and outro is {total:.2f}s; expected {expected:.2f}s"
        )
    from ....common import export_subtitles

    export_subtitles({"shots": story["shots"]}, candidate, offset=DURATION)
    meta = {
        "duration": DURATION,
        "outro_duration": OUTRO,
        "outro_still": "intro/outro-frame.jpg",
        "body": body.name,
        "body_sha256": file_digest(body),
        "film_sha256": file_digest(film),
        "film_duration": round(total, 3),
        "hero_frame": str(hero) if hero else None,
        "still": "intro/intro-frame.jpg",
        "title": story["title"],
        "genre": genre,
    }
    _save(meta_path, meta)
    return meta


def offset(candidate):
    """Seconds of intro before the reviewed body in candidate/film.mp4 (0 if none)."""
    path = Path(candidate) / "intro.json"
    return float(json.loads(path.read_text())["duration"]) if path.exists() else 0.0


def outro_seconds(candidate):
    """Seconds of outro after the reviewed body (0 if none)."""
    path = Path(candidate) / "intro.json"
    return (
        float(json.loads(path.read_text()).get("outro_duration", 0))
        if path.exists()
        else 0.0
    )
