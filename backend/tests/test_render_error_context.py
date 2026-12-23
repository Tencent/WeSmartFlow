"""A runtime failure should expose the value's declaration, not only its last use."""

from services.explainer_video.lab.director.render.canvas import worker_error


def test_numeric_failure_points_back_to_the_referenced_declaration():
    source = """function draw(ctx,t,d,A){
 const M=A.calculation();
 const endValue=M.value("terminal");
 const shown=endValue[1];
 A.text(ctx,shown.toFixed(1),400.0,300.0);
}"""
    stderr = "TypeError: Cannot read properties of undefined (reading 'toFixed')\n    at draw (eval at setup (host.js:1:1), <anonymous>:7:19)"
    message = worker_error(stderr, source)
    assert "line 4" in message and "const shown=endValue[1]" in message
    assert "line 3" in message and 'M.value("terminal")' in message
    assert len(message) < 2400


def test_unrelated_declarations_are_not_dumped_into_the_error():
    source = """function draw(ctx,t,d,A){
 const unused="private irrelevant prose";
 const x=undefined;
 A.text(ctx,"label",x,300.0);
}"""
    stderr = 'Error: text "label" was drawn at x=undefined, y=300, size=24\n    at draw (eval at setup (host.js:1:1), <anonymous>:6:4)'
    message = worker_error(stderr, source)
    assert "const x=undefined" in message
    assert "private irrelevant prose" not in message
