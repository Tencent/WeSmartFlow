"""A connector may fail to find a route, but may not cross protected text."""

import subprocess
from pathlib import Path

HOST = (
    Path(__file__).parents[1]
    / "services/explainer_video/lab/director/render/canvas_host.js"
)


def test_route_avoids_labels_and_boundaries_and_has_bounded_geometry():
    source = HOST.read_text()
    a = source.index(" function clearRoute(")
    b = source.index("\n // clearRoute end", a)
    script = (
        source[a:b]
        + """
const obstacle=[300,180,480,420];
const route=clearRoute([120,300],[720,300],[obstacle],12);
if(route.length<4)throw Error("did not detour");
for(let i=1;i<route.length;i++){
 const a=route[i-1],b=route[i];
 if(a[0]!==b[0]&&a[1]!==b[1])throw Error("non orthogonal route");
 if(a[1]===b[1]&&a[1]>168&&a[1]<432&&Math.max(Math.min(a[0],b[0]),288)<Math.min(Math.max(a[0],b[0]),492))throw Error("crossed protected region");
}
if(JSON.stringify(route)!==JSON.stringify(clearRoute([120,300],[720,300],[obstacle],12)))throw Error("nondeterministic");
let failed=false;try{clearRoute([350,300],[720,300],[obstacle],12)}catch(e){failed=true}
if(!failed)throw Error("a start inside a protected region was accepted");
try{clearRoute([350,300],[720,300],[obstacle],12)}catch(e){if(!e.message.includes("safe external ports"))throw Error("error lacks measured recovery options");}
console.log(JSON.stringify(route));
"""
    )
    r = subprocess.run(["node", "-e", script], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_real_connector_routes_after_measured_text(tmp_path):
    from services.explainer_video.lab.director.render.canvas import capture

    source = """const KEY_FRAMES=[[1.0,"relationship visible"],[2.0,"relationship visible"],[3.0,"relationship visible"]];
function draw(ctx,t,d,A){
 A.backdrop(ctx,{grain:false});
 A.textBlock(ctx,"说明文字要可读",[380.0,270.0,680.0,340.0],{size:26.0,color:"ink"});
 const r=A.routeLink(ctx,[170.0,300.0],[1000.0,300.0],{color:"blue",padding:18.0});
 A.dot(ctx,170.0,300.0,22.0+t,"blue");
 return {points:r.points};
}"""
    shot = {
        "id": "route",
        "duration": 4,
        "captions": [
            {
                "start": 0,
                "end": 4,
                "zh": "连接绕开文字。",
                "en": "The link avoids text.",
            }
        ],
    }
    r = capture(tmp_path, shot, source)
    assert not r["worker"]["errors"]
    assert not [
        x
        for x in r["layout_issues"]
        if x["kind"] in {"text_over_graphics", "text_collision", "text_masks_graphics"}
    ]
    assert all(len(s["state"]["points"]) >= 4 for s in r["worker"]["states"])
