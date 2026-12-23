"""Render a discrete grid from one logical cell table and inspect the actual result."""

from collections import Counter

import pytest

from services.explainer_video.lab.director.render.canvas import capture


_CALCULATION = """
function buildModel(t,d,A){
 const columnCount=COLUMNS, rowCount=ROWS;
 const cells=[];
 for(let row=0;row<rowCount;row++){
  for(let column=0;column<columnCount;column++){
   cells.push([column,row,GROUP]);
  }
 }
 const phase=t<2.0?0:t<3.0?1:2;
 return A.model("cell-table",{
  inputs:{columnCount,rowCount,cells,phase},
  derived:{
   visible:{deps:["cells","phase"],compute:(all,step)=>all.filter(cell=>cell[2]<=step)},
   occupied:{deps:["visible"],compute:shown=>shown.length}
  }
 });
}
"""

_DRAW = """
const KEY_FRAMES=[[1.0,"初始格位"],[2.5,"添加一组格位"],[3.5,"全部格位"]];
function draw(ctx,t,d,A){
 const M=A.calculation();
 const columns=M.value("columnCount"), rows=M.value("rowCount");
 const visible=M.value("visible");
 const palette=["ink","blue","coral"];
 A.backdrop(ctx,{grain:false});
 A.heading(ctx,"在同一张网格上比较格位");
 A.subject(ctx,"网格",()=>{
  const frame=A.plane(ctx,[200.0,150.0,680.0,530.0],{
   range:[0.0,columns,0.0,rows],axes:false,grid:false
  });
  for(let column=0;column<=columns;column++){
   A.segment(ctx,[column,0.0],[column,rows],{plane:frame,color:"hair"});
  }
  for(let row=0;row<=rows;row++){
   A.segment(ctx,[0.0,row],[columns,row],{plane:frame,color:"hair"});
  }
  for(const [column,row,group] of visible){
   const x=column+SHIFT, x2=x+1.0, y2=row+1.0;
   A.region(ctx,"cell-"+column+"-"+row,[[x,row],[x2,row],[x2,y2],[x,y2]],{
    plane:frame,color:palette[group],fill:0.36,width:1.0
   });
  }
 });
 A.modelReadout(ctx,"occupied","格数",M.ref("occupied"),860.0,280.0,{digits:0});
 return {};
}
"""


@pytest.mark.parametrize(
    "columns,rows,group,counts",
    [
        (3, 3, "Math.max(column,row)", (1, 4, 9)),
        (4, 3, "(column+row)%3", (4, 8, 12)),
    ],
)
def test_disjoint_groups_use_one_grid_projection(
    tmp_path, columns, rows, group, counts
):
    plan = {
        "id": "grid-layers",
        "duration": 4,
        "captions": [],
        "calculation_source": (
            _CALCULATION.replace("COLUMNS", str(columns))
            .replace("ROWS", str(rows))
            .replace("GROUP", group)
        ),
        "model_relations": [
            {
                "id": "actual-count",
                "relation": "equal",
                "left": {"object": "occupied"},
                "right": {"node": "occupied"},
                "when": [1, 3.9],
            },
        ],
    }
    good = capture(tmp_path / "valid", plan, _DRAW.replace("SHIFT", "0.0"))
    assert {row["status"] for row in good["worker"]["relation_observations"]} == {
        "passed"
    }
    for state, count in zip(good["worker"]["states"], counts):
        assert measured_occupancy(state, columns, rows) == count

    # Independent pixel placement still produces a valid readout and source declarations.
    # Project the logical cell positions independently and catch the real displacement.
    wrong = capture(tmp_path / "displaced", plan, _DRAW.replace("SHIFT", "1.0"))
    assert {row["status"] for row in wrong["worker"]["relation_observations"]} == {
        "passed"
    }
    for state in wrong["worker"]["states"]:
        with pytest.raises(AssertionError, match="actual cell vertices"):
            measured_occupancy(state, columns, rows)


def measured_occupancy(state, columns, rows):
    expected = state["models"]["cell-table"]["values"]["visible"]
    actual = state["geometry"]
    cells = {name: item for name, item in actual.items() if name.startswith("cell-")}
    assert len(cells) == state["model_bindings"]["occupied"]["value"]
    evidence = Counter(tuple(map(tuple, item["vertices"])) for item in cells.values())
    assert max(evidence.values()) == 1
    unit = min(480 / columns, 380 / rows)
    origin_x = 200 + (480 - columns * unit) / 2
    origin_y = 530 - (380 - rows * unit) / 2
    for column, row, _ in expected:
        render = cells[f"cell-{column}-{row}"]
        vertices = [
            (origin_x + x * unit, origin_y - y * unit)
            for x, y in (
                (column, row),
                (column + 1, row),
                (column + 1, row + 1),
                (column, row + 1),
            )
        ]
        for actual_xy, expected_xy in zip(render["vertices"], vertices):
            assert actual_xy == pytest.approx(expected_xy), (
                "actual cell vertices diverge from grid"
            )
    return len(cells)
