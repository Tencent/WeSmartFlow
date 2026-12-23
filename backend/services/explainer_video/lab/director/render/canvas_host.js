/* Topic-neutral drawing host. Topic geometry and direction live in agent source. */
(() => {
 'use strict';
 const W=1280,H=720,cv=document.getElementById('scene'),ctx=cv.getContext('2d');cv.width=W;cv.height=H;
 let payload,artist,keyFrames=null,guideImage,labels=[],cardBoxes=[],containerBoxes=[],stageBoxes=[],spatioTemporalIssues=[],frameActors=[],frameRawBoxes=[],frameMapDrawn=false,frameMapElements=0,cardSeq=0,captionLayout=null,standard,suppressText=false,calculationFactory=null,frameCalculation=null;
 const clamp=(v,a=0,b=1)=>Math.max(a,Math.min(b,v)),lerp=(a,b,q)=>a+(b-a)*q;
 const FONTS={sans:'"PingFang SC","Hiragino Sans GB","SF Pro Display","Noto Sans CJK SC",sans-serif',
  serif:'Georgia,"Songti SC",serif',
  display:'"Songti SC","STSong","Noto Serif CJK SC",Georgia,serif',
  display_dark:'"PingFang SC","Hiragino Sans GB","SF Pro Display","Noto Sans CJK SC",sans-serif',
  mono:'"SF Mono","JetBrains Mono",Menlo,"PingFang SC",monospace',
  eyebrow:'"SF Pro Text","Avenir Next","PingFang SC",sans-serif'};
 // Subtle Pangu spacing for Chinese subtitles (CJK <-> Latin/digit breathing room).
 const pangu=s=>String(s||"").replace(/([\u4e00-\u9fff])([A-Za-z0-9])/g,"$1 $2").replace(/([A-Za-z0-9%])([\u4e00-\u9fff])/g,"$1 $2");
 const smooth=q=>{q=clamp(q);return q*q*(3-2*q);};
 const ramp=(t,a,b)=>smooth((t-a)/Math.max(.001,b-a));
 // 11-13 soap2: line/dot used to take the colour literally, so a palette key ("sun") went straight into
 // strokeStyle, the canvas ignored it and kept the previous colour — the oil chains came out black while the
 // author's source said SUN. A.label/A.text/A.card already resolved keys through col(); line/dot now do too.
 const PAL_ALIAS={gold:"sun",amber:"sun",yellow:"sun",cyan:"teal",green:"teal",red:"coral",orange:"coral",white:"ink",gray:"muted",grey:"muted"};
 const palColor=(c,fallback)=>{if(c===undefined||c===null||c==='')return fallback;
   const p=(typeof standard!=='undefined'&&standard)?standard.palette:null;
   if(p){const k=String(c).trim().toLowerCase();if(p[c])return p[c];if(p[k])return p[k];if(PAL_ALIAS[k]&&p[PAL_ALIAS[k]])return p[PAL_ALIAS[k]];}
   return c;};
 const line=(c,x,y,xx,yy,color='#fff',width=2,alpha=1)=>{c.save();c.globalAlpha*=alpha;c.strokeStyle=palColor(color,'#fff');c.lineWidth=width;c.lineCap='round';c.beginPath();c.moveTo(x,y);c.lineTo(xx,yy);c.stroke();c.restore();};
 const dot=(c,x,y,r,color='#fff',alpha=1)=>{if(r<=0)return;c.save();c.globalAlpha*=alpha;c.fillStyle=palColor(color,'#fff');c.beginPath();c.arc(x,y,r,0,Math.PI*2);c.fill();c.restore();};
 // ---- 11-07 text settling (admin: cut the render/fix loop). v7 bench: 75% of renders failed the checks; the slowest shots
 // failed on text_collision every time (determinant s5 24/24, harness s5 29/33) while authors nudged coordinates by hand.
 // A scene label that lands on text already drawn in this frame is moved, by the smallest step that clears it, and the
 // move is reported (render_preview text_auto_fitted). The step is scaled by the other label's opacity, so a label glides
 // aside while the other fades in instead of jumping. noAvoid: pinned text (ticks, matrix entries, tokens, card
 // titles, heading, captions).
 let noAvoid=false;
 function avoidShift(b,alpha){
  const safe=sceneArea(),hits=[];
  // Half a pixel: with 2 px of slack the avoider itself treated a 1.9 px overlap as clear and moved a label
  // right on top of its neighbour (11-09 pigeon s2, eighth name pressed into the row above).
  const clash=(bb,l)=>bb[0]<l.bounds[2]-1&&bb[2]>l.bounds[0]+1&&bb[1]<l.bounds[3]-1&&bb[3]>l.bounds[1]+1;
  const others=labels.filter(l=>l.role!=='caption'&&l.bounds&&(l.alpha??1)>=.15&&!((l.alpha??1)<.97&&alpha<.97&&(l.alpha??1)+alpha<=1.15));
  for(const l of others)if(clash(b,l))hits.push(l);
  if(!hits.length)return null;
  const w=b[2]-b[0],h=b[3]-b[1],cands=[];
  for(const l of hits){cands.push([0,l.bounds[3]+4-b[1]],[0,l.bounds[1]-4-b[3]],[l.bounds[2]+6-b[0],0],[l.bounds[0]-6-b[2],0]);}
  const lim=Math.max(56,h*2.6);
  const ok=([dx,dy])=>{const bb=[b[0]+dx,b[1]+dy,b[2]+dx,b[3]+dy];
   return Math.abs(dx)<=Math.max(lim,w*.6)&&Math.abs(dy)<=lim&&bb[0]>=safe[0]&&bb[2]<=safe[2]&&bb[1]>=safe[1]&&bb[3]<=safe[3]&&!others.some(l=>clash(bb,l));};
  const best=cands.filter(ok).sort((a,b2)=>Math.hypot(...a)-Math.hypot(...b2))[0];
  if(!best)return null;
  const weight=Math.max(...hits.map(l=>clamp(((l.alpha??1)-.15)/.5)));
  return [best[0]*weight,best[1]*weight,hits.map(l=>String(l.text).slice(0,20))];
 }
 // Text whose colour is too close to what is already drawn under it (contrast < 3:1, as checks/layout.low_contrast) is
 // drawn in ink or paper instead, whichever reads better there (v7 harness: 50 renders failed on text_low_contrast).
 function lum(r,g,b){const f=v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;};return .2126*f(r)+.7152*f(g)+.0722*f(b);}
 function parseColor(v){if(typeof v!=='string')return null;v=v.trim().toLowerCase();let m;
  if((m=/^#([0-9a-f]{6})([0-9a-f]{2})?$/.exec(v)))return [parseInt(m[1].slice(0,2),16),parseInt(m[1].slice(2,4),16),parseInt(m[1].slice(4,6),16),m[2]?parseInt(m[2],16)/255:1];
  if((m=/^rgba?\(([^)]+)\)$/.exec(v))){const q=m[1].split(/[ ,\/]+/).filter(Boolean).map(Number);return [q[0],q[1],q[2],q.length>3?q[3]:1];}
  return null;}
 function readableColor(c,b,color){
  const own=parseColor(color);if(!own||c.globalAlpha<.15)return null;
  const X0=Math.max(0,Math.floor(b[0])),Y0=Math.max(0,Math.floor(b[1])),X1=Math.min(W,Math.ceil(b[2])),Y1=Math.min(H,Math.ceil(b[3]));
  if(X1-X0<2||Y1-Y0<2)return null;
  let d;try{d=c.getImageData(X0,Y0,X1-X0,Y1-Y0).data;}catch(e){return null;}
  let L=0,n=0;for(let i=0;i<d.length;i+=16){L+=lum(d[i],d[i+1],d[i+2]);n++;}
  if(!n)return null;const bg=L/n,a=c.globalAlpha*own[3],ratio=x=>{const t=a*x+(1-a)*bg,hi=Math.max(t,bg),lo=Math.min(t,bg);return (hi+.05)/(lo+.05);};
  if(ratio(lum(own[0],own[1],own[2]))>=3)return null;
  const pal=standard.palette,best=[pal.ink,pal.paper].map(v=>[v,parseColor(v)]).filter(([,q])=>q).map(([v,q])=>[v,ratio(lum(q[0],q[1],q[2]))]).sort((x,y)=>y[1]-x[1])[0];
  return best&&best[1]>ratio(lum(own[0],own[1],own[2]))?best[0]:null;
 }
 function text(c,value,x,y,size=24,color='#eee',align='center',family='sans',weight=null){
  let bound=null;
  if(value&&typeof value==='object'){
   const spec=value;geometryId(spec.id);
   const scalar=modelScalar(spec.value,spec.component,"A.text");
   const digits=spec.digits??2,alpha=spec.progress??1;
   if(!Number.isInteger(digits)||digits<0||digits>8||!Number.isFinite(alpha)||alpha<0||alpha>1)
    throw Error("A.text bound value needs a scalar model ref, digits 0–8 and progress 0–1");
   if((spec.prefix!==undefined&&typeof spec.prefix!=="string")||(spec.suffix!==undefined&&typeof spec.suffix!=="string"))
    throw Error("A.text bound prefix/suffix must be strings; the numeric text is formatted from the model");
   bound={id:spec.id,reference:spec.value,alpha,component:spec.component};value=(spec.prefix||"")+scalar.toFixed(digits)+(spec.suffix||"");
  }
  if(!value)return;
  value=String(value).replace(/\\%/g,"%");
  // A non-numeric position (undefined field, NaN arithmetic) used to crash the layout checks with a cryptic
  // Python error (smoke 11-05: 16 renders). Fail here instead, with the text and the values, so the stack points at the author's line.
  if(!Number.isFinite(x)||!Number.isFinite(y)||!Number.isFinite(size))throw new Error(`text "${String(value).slice(0,24)}" was drawn at x=${x}, y=${y}, size=${size}: a value you passed is undefined or NaN (for example a layout field that does not exist, such as L.side when the layout has no side; inspect A.layout's result) — use real numbers`);c.save();
  if(bound)c.globalAlpha*=bound.alpha;
  const dark=standard&&standard.theme==="dark";
  const famKey=(family==="display"&&dark)?"display_dark":family;
  const wStr=weight!=null?`${weight} `:(family==="display"?"600 ":family==="eyebrow"?"600 ":family==="mono"?"500 ":"");
  const font=sz=>`${wStr}${sz}px ${FONTS[famKey]||FONTS.sans}`;
  color=palColor(color,standard&&standard.palette?standard.palette.ink:'#eee');
  c.font=font(size);c.fillStyle=color;c.textAlign=align;c.textBaseline='middle';
  // Auto-fit (v4 audit T5: authors spent up to 7 renders per shot moving text that crossed the scene's safe area).
  // Scene text that would cross the safe area is first shrunk (not below note_min) if it is too wide, then moved
  // inside; the move is recorded on the label and reported by render_preview. Captions and the heading are not touched.
  let fitted=null;
  if(!captionText&&!measuringStageFit){
   const safe=sceneArea(),tr0=c.getTransform();
   const devBox=mm=>{const pts=[[-mm.actualBoundingBoxLeft,-mm.actualBoundingBoxAscent],[mm.actualBoundingBoxRight,mm.actualBoundingBoxDescent]].map(([dx,dy])=>new DOMPoint(x+dx,y+dy).matrixTransform(tr0));
    return [Math.min(pts[0].x,pts[1].x),Math.min(pts[0].y,pts[1].y),Math.max(pts[0].x,pts[1].x),Math.max(pts[0].y,pts[1].y)];};
   let b=devBox(c.measureText(value));const room=safe[2]-safe[0]-8,floor=standard.type.note_min||18,orig=size;
   if(b[2]-b[0]>room&&size>floor){size=Math.max(floor,size*room/(b[2]-b[0]));c.font=font(size);b=devBox(c.measureText(value));}
   const dx=b[0]<safe[0]?safe[0]-b[0]+1:b[2]>safe[2]?safe[2]-b[2]-1:0,dy=b[1]<safe[1]?safe[1]-b[1]+1:b[3]>safe[3]?safe[3]-b[3]-1:0;
   let mx=0,my=0;
   if((dx||dy)&&b[2]-b[0]<=room+8){
    // A moved label must not land on text that is already there: step it up or down by its own height (≤3 steps).
    const hit=bb=>labels.some(l=>l.role!=='caption'&&(l.alpha??1)>=.15&&l.bounds&&bb[0]<l.bounds[2]&&bb[2]>l.bounds[0]&&bb[1]<l.bounds[3]&&bb[3]>l.bounds[1]);
    const h=b[3]-b[1]+6,shift=(ddx,ddy)=>[b[0]+ddx,b[1]+ddy,b[2]+ddx,b[3]+ddy];mx=dx;my=dy;
    if(hit(shift(mx,my)))for(const k of [1,-1,2,-2,3,-3]){const yy=dy+k*h,bb=shift(dx,yy);if(bb[1]>=safe[1]&&bb[3]<=safe[3]&&!hit(bb)){my=yy;break;}}
    const inv=tr0.inverse(),o=new DOMPoint(0,0).matrixTransform(inv),q=new DOMPoint(mx,my).matrixTransform(inv);x+=q.x-o.x;y+=q.y-o.y;}
   if(mx||my||size!==orig)fitted={moved:[Math.round(mx),Math.round(my)],size_from:orig!==size?orig:undefined,size:Math.round(size)};
   const tr1=c.getTransform(),b1=devBox(c.measureText(value));
   const sh=noAvoid?null:avoidShift(b1,c.globalAlpha);
   if(sh&&(Math.abs(sh[0])>.5||Math.abs(sh[1])>.5)){const inv=tr1.inverse(),o=new DOMPoint(0,0).matrixTransform(inv),q=new DOMPoint(sh[0],sh[1]).matrixTransform(inv);x+=q.x-o.x;y+=q.y-o.y;
    fitted={...(fitted||{}),avoided:sh[2],shift:[Math.round(sh[0]),Math.round(sh[1])]};}
   const fixed=layoutProbe||regionScan&&suppressText?null:readableColor(c,sh?[b1[0]+sh[0],b1[1]+sh[1],b1[2]+sh[0],b1[3]+sh[1]]:b1,c.fillStyle);
   if(fixed){fitted={...(fitted||{}),recolored:[String(c.fillStyle),fixed]};c.fillStyle=fixed;}
  }
  if(!suppressText){
   if(dark&&(family==="display"||captionText)){
    c.save();c.shadowColor="rgba(0,0,0,0.45)";c.shadowBlur=family==="display"?10:6;c.shadowOffsetY=2;
    c.fillText(value,x,y);c.restore();
   }else{c.fillText(value,x,y);}
  }
  const m=c.measureText(value),w=m.width,alpha=c.globalAlpha;
  const corners=[[-m.actualBoundingBoxLeft,-m.actualBoundingBoxAscent],[m.actualBoundingBoxRight,-m.actualBoundingBoxAscent],[-m.actualBoundingBoxLeft,m.actualBoundingBoxDescent],[m.actualBoundingBoxRight,m.actualBoundingBoxDescent]].map(([dx,dy])=>new DOMPoint(x+dx,y+dy).matrixTransform(c.getTransform()));
  const transform=c.getTransform(),scale=Math.min(Math.hypot(transform.a,transform.b),Math.hypot(transform.c,transform.d));
  const bounds=[Math.min(...corners.map(p=>p.x)),Math.min(...corners.map(p=>p.y)),Math.max(...corners.map(p=>p.x)),Math.max(...corners.map(p=>p.y))];
  labels.push({text:value,x,y,width:w,size,align,alpha,scale,color:typeof c.fillStyle==='string'?c.fillStyle:null,bounds,
    source_line:agentFrames()[0]?.line??null,...(bound?{object_id:bound.id}:{}),...(fitted?{fitted}:{})});
  if(bound){bindModel(bound.id,bound.reference,alpha,"text",bound.component);geometry[bound.id]={type:"text",bounds,alpha};}
  c.restore();
 }
 function glow(c,x,y,r,color,alpha=.3){if(r<=0)return;color=palColor(color,'#fff');stageMeasureSkip++;c.save();try{c.globalAlpha*=alpha;const g=c.createRadialGradient(x,y,0,x,y,r);g.addColorStop(0,color);g.addColorStop(1,'transparent');c.fillStyle=g;c.fillRect(x-r,y-r,r*2,r*2);}finally{c.restore();stageMeasureSkip--;}}
 function beam(c,x,y,xx,yy,color,width=3,alpha=1){color=palColor(color,'#fff');c.save();c.globalAlpha*=alpha;c.shadowColor=color;c.shadowBlur=14;line(c,x,y,xx,yy,color,width);c.shadowBlur=0;c.restore();}
 function wave(c,x,y,xx,yy,period,amp,phase,color,width=3,alpha=1){color=palColor(color,'#fff');const dx=xx-x,dy=yy-y,L=Math.hypot(dx,dy);if(L<.1)return;c.save();c.globalAlpha*=alpha;c.strokeStyle=color;c.lineWidth=width;c.lineCap='round';c.beginPath();for(let n=0;n<=150;n++){const p=n/150,off=Math.sin(p*L/period*Math.PI*2-phase)*amp*Math.sin(Math.PI*p);const X=x+dx*p-dy/L*off,Y=y+dy*p+dx/L*off;n?c.lineTo(X,Y):c.moveTo(X,Y);}c.stroke();c.restore();}
 function guide(c,x,y,size=45,look=1){if(!guideImage)return;c.save();c.translate(x,y);c.drawImage(guideImage,-size/2,-size/2,size,size);if(Math.abs(look)>.1){line(c,size*.22*look,size*.1,size*.46*look,-size*.12,'#64dce5',2);dot(c,size*.48*look,-size*.14,2.4,'#a6faff');}c.restore();}
 // Notation: a bracket's end ticks always point inward, toward the entries.
 function bracket(c,x,y0,y1,side="left",color="#203247",width=2,tick=0){
  const k=tick||Math.max(5,Math.min(12,(y1-y0)*.12)),d=side==="right"?-1:1;
  c.save();c.strokeStyle=color;c.lineWidth=width;c.lineCap="butt";c.lineJoin="miter";
  c.beginPath();c.moveTo(x+d*k,y0);c.lineTo(x,y0);c.lineTo(x,y1);c.lineTo(x+d*k,y1);c.stroke();c.restore();
 }
 // Matrix / column vector / determinant laid out from its entries; returns its box.
 function matrix(c,rows,cx,cy,size=24,color="#203247",kind="bracket",delimColor=null){
  rows=(rows||[]).map(r=>Array.isArray(r)?r:[r]);
  const n=Math.max(1,rows.length),m=Math.max(1,...rows.map(r=>r.length));
  c.save();c.font=`${size}px "PingFang SC","Noto Sans CJK SC",sans-serif`;
  const colW=[];for(let j=0;j<m;j++)colW.push(Math.max(size*.6,...rows.map(r=>r[j]==null?0:c.measureText(String(r[j])).width)));
  c.restore();
  const gap=size*.9,rowH=size*1.4,padX=size*.45,padY=size*.3;
  const innerW=colW.reduce((a,b)=>a+b,0)+gap*(m-1),innerH=rowH*n,left=cx-innerW/2,top=cy-innerH/2;
  let x=left;const columns=colW.map(w=>{const mid=x+w/2;x+=w+gap;return mid;});
  const rowY=rows.map((_,i)=>top+rowH*(i+.5));
  noAvoid=true;try{rows.forEach((r,i)=>r.forEach((v,j)=>{if(v!=null&&v!=="")text(c,String(v),columns[j],rowY[i],size,color);}));}finally{noAvoid=false;}
  const L=left-padX,R=left+innerW+padX,T=top-padY,B=top+innerH+padY,dc=delimColor||color,lw=Math.max(1.5,size/12);
  if(kind==="paren"){const bow=Math.min(size*.5,(B-T)*.18);c.save();c.strokeStyle=dc;c.lineWidth=lw;c.beginPath();
   c.moveTo(L+bow,T);c.quadraticCurveTo(L-bow*.6,(T+B)/2,L+bow,B);c.moveTo(R-bow,T);c.quadraticCurveTo(R+bow*.6,(T+B)/2,R-bow,B);c.stroke();c.restore();}
  else if(kind==="bar"){line(c,L,T,L,B,dc,lw);line(c,R,T,R,B,dc,lw);}
  else{bracket(c,L,T,B,"left",dc,lw);bracket(c,R,T,B,"right",dc,lw);}
  return {left:L,right:R,top:T,bottom:B,width:R-L,height:B-T,columns,rowY};
 }

 // ---- Math typesetting: TeX math laid out as boxes (no floating exponents). ----
 // 11-06 (admin: support as much LaTeX as possible): environments (matrix family, cases, aligned/align/gathered/split,
 // array), \left…\middle…\right with drawn delimiters, big operators with limits, fonts (\mathbf \mathbb \mathcal …),
 // accents and over/under braces over groups, \overset/\underset/\stackrel, \binom, \sqrt[n], \boxed, \not, \phantom,
 // spacing commands, \tag/\label dropped. Unknown commands are still reported (math_unknown_command).
 const MATH_SYM={alpha:"α",beta:"β",gamma:"γ",delta:"δ",epsilon:"ϵ",varepsilon:"ε",zeta:"ζ",eta:"η",theta:"θ",vartheta:"ϑ",iota:"ι",kappa:"κ",varkappa:"ϰ",
  lambda:"λ",mu:"μ",nu:"ν",xi:"ξ",omicron:"ο",pi:"π",varpi:"ϖ",rho:"ρ",varrho:"ϱ",sigma:"σ",varsigma:"ς",tau:"τ",upsilon:"υ",phi:"ϕ",varphi:"φ",chi:"χ",psi:"ψ",omega:"ω",
  Gamma:"Γ",Delta:"Δ",Theta:"Θ",Lambda:"Λ",Xi:"Ξ",Pi:"Π",Sigma:"Σ",Upsilon:"Υ",Phi:"Φ",Psi:"Ψ",Omega:"Ω",digamma:"ϝ",
  times:"×",cdot:"·",cdotp:"·",ldotp:".",div:"÷",pm:"±",mp:"∓",ast:"∗",star:"⋆",circ:"∘",bullet:"•",oplus:"⊕",ominus:"⊖",otimes:"⊗",oslash:"⊘",odot:"⊙",
  wedge:"∧",land:"∧",vee:"∨",lor:"∨",neg:"¬",lnot:"¬",setminus:"∖",smallsetminus:"∖",cap:"∩",cup:"∪",sqcap:"⊓",sqcup:"⊔",uplus:"⊎",amalg:"⨿",dagger:"†",ddagger:"‡",
  wr:"≀",diamond:"⋄",bigtriangleup:"△",bigtriangledown:"▽",triangleleft:"◁",triangleright:"▷",
  le:"≤",leq:"≤",leqslant:"⩽",ge:"≥",geq:"≥",geqslant:"⩾",ne:"≠",neq:"≠",lt:"<",gt:">",nless:"≮",ngtr:"≯",nleq:"≰",ngeq:"≱",ll:"≪",gg:"≫",lll:"⋘",ggg:"⋙",
  approx:"≈",approxeq:"≊",sim:"∼",simeq:"≃",cong:"≅",equiv:"≡",asymp:"≍",doteq:"≐",propto:"∝",triangleq:"≜",coloneqq:"≔",
  prec:"≺",succ:"≻",preceq:"⪯",succeq:"⪰",lesssim:"≲",gtrsim:"≳",
  in:"∈",notin:"∉",ni:"∋",owns:"∋",subset:"⊂",supset:"⊃",subseteq:"⊆",supseteq:"⊇",subsetneq:"⊊",supsetneq:"⊋",nsubseteq:"⊈",sqsubseteq:"⊑",sqsupseteq:"⊒",
  mid:"∣",nmid:"∤",parallel:"∥",nparallel:"∦",perp:"⊥",vdash:"⊢",dashv:"⊣",models:"⊨",vDash:"⊨",bowtie:"⋈",
  to:"→",rightarrow:"→",leftarrow:"←",gets:"←",leftrightarrow:"↔",Rightarrow:"⇒",Leftarrow:"⇐",Leftrightarrow:"⇔",implies:"⟹",impliedby:"⟸",iff:"⟺",
  longrightarrow:"⟶",longleftarrow:"⟵",longleftrightarrow:"⟷",Longrightarrow:"⟹",Longleftarrow:"⟸",Longleftrightarrow:"⟺",mapsto:"↦",longmapsto:"⟼",
  uparrow:"↑",downarrow:"↓",updownarrow:"↕",Uparrow:"⇑",Downarrow:"⇓",Updownarrow:"⇕",nearrow:"↗",searrow:"↘",swarrow:"↙",nwarrow:"↖",
  hookrightarrow:"↪",hookleftarrow:"↩",rightharpoonup:"⇀",rightharpoondown:"⇁",leftharpoonup:"↼",rightleftharpoons:"⇌",leftrightharpoons:"⇋",
  rightleftarrows:"⇄",leftrightarrows:"⇆",twoheadrightarrow:"↠",rightsquigarrow:"⇝",leadsto:"⇝",circlearrowleft:"↺",circlearrowright:"↻",
  infty:"∞",partial:"∂",nabla:"∇",forall:"∀",exists:"∃",nexists:"∄",emptyset:"∅",varnothing:"∅",aleph:"ℵ",beth:"ℶ",hbar:"ℏ",hslash:"ℏ",ell:"ℓ",wp:"℘",Re:"ℜ",Im:"ℑ",
  imath:"ı",jmath:"ȷ",complement:"∁",top:"⊤",bot:"⊥",angle:"∠",measuredangle:"∡",sphericalangle:"∢",triangle:"△",square:"□",Box:"□",blacksquare:"■",
  lozenge:"◊",blacklozenge:"⧫",checkmark:"✓",therefore:"∴",because:"∵",prime:"′",backprime:"‵",degree:"°",sharp:"♯",flat:"♭",natural:"♮",
  clubsuit:"♣",diamondsuit:"♢",heartsuit:"♡",spadesuit:"♠",S:"§",P:"¶",copyright:"©",dag:"†",ddag:"‡",
  cdots:"⋯",ldots:"…",dots:"…",dotsc:"…",dotsb:"⋯",dotsm:"⋯",dotsi:"⋯",dotso:"…",vdots:"⋮",ddots:"⋱",iddots:"⋰",colon:":",
  lfloor:"⌊",rfloor:"⌋",lceil:"⌈",rceil:"⌉",langle:"⟨",rangle:"⟩",lvert:"|",rvert:"|",vert:"|",lVert:"‖",rVert:"‖",Vert:"‖",backslash:"∖",
  sum:"∑",prod:"∏",coprod:"∐",int:"∫",iint:"∬",iiint:"∭",oint:"∮",oiint:"∯",bigcup:"⋃",bigcap:"⋂",bigoplus:"⨁",bigotimes:"⨂",bigodot:"⨀",bigvee:"⋁",bigwedge:"⋀",
  bigsqcup:"⨆",biguplus:"⨄",
  "{":"{","}":"}","%":"%","$":"$","#":"#","&":"&","_":"_","|":"‖"};
 const MATH_ACCENT={bar:"\u0304",overline:"\u0304",hat:"\u0302",widehat:"\u0302",tilde:"\u0303",widetilde:"\u0303",vec:"\u20D7",overrightarrow:"\u20D7",
  dot:"\u0307",ddot:"\u0308",dddot:"\u20DB",acute:"\u0301",grave:"\u0300",breve:"\u0306",check:"\u030C",mathring:"\u030A",underline:"\u0332",overleftarrow:"\u20D6"};
 const MATH_FN=new Set(["det","sin","cos","tan","cot","sec","csc","arcsin","arccos","arctan","arccot","sinh","cosh","tanh","coth","log","ln","lg","exp","lim","liminf","limsup",
  "max","min","sup","inf","dim","ker","rank","deg","gcd","lcm","arg","hom","Pr","tr","Tr","sgn","sign","mod","var","Var","cov","Cov","diag","span","im","id","ord","erf"]);
 // Operators whose sub/superscripts sit below/above (display style).
 const MATH_LIMITS=new Set(["sum","prod","coprod","bigcup","bigcap","bigoplus","bigotimes","bigodot","bigvee","bigwedge","bigsqcup","biguplus","lim","liminf","limsup","max","min","sup","inf","argmax","argmin","det","gcd","Pr"]);
 const MATH_BIG=new Set(["sum","prod","coprod","int","iint","iiint","oint","oiint","bigcup","bigcap","bigoplus","bigotimes","bigodot","bigvee","bigwedge","bigsqcup","biguplus"]);
 const MATH_SPACE={",":.17,":":.22,">":.22,";":.28," ":.28,"!":-.17,quad:1,qquad:2,enspace:.5,thinspace:.17,medspace:.22,thickspace:.28,negthinspace:-.17,enskip:.5};
 const MATH_IGNORE=new Set(["displaystyle","textstyle","scriptstyle","scriptscriptstyle","limits","nolimits","nonumber","notag","nobreak","allowbreak","hfill","relax","strut","mathstrut","big","Big","bigg","Bigg","bigl","bigr","Bigl","Bigr","biggl","biggr","Biggl","Biggr","bigm","Bigm"]);
 const MATH_FONT={mathbf:"bold",boldsymbol:"bold",bm:"bold",textbf:"bold",pmb:"bold",mathrm:"rm",textrm:"rm",text:"rm",textnormal:"rm",mbox:"rm",hbox:"rm",operatorname:"op",
  mathit:"it",textit:"it",emph:"it",mathsf:"sf",textsf:"sf",mathtt:"tt",texttt:"tt",mathbb:"bb",mathcal:"cal",mathscr:"cal",mathfrak:"frak"};
 const MATH_ENV={matrix:["",""],pmatrix:["(",")"],bmatrix:["[","]"],Bmatrix:["{","}"],vmatrix:["|","|"],Vmatrix:["‖","‖"],smallmatrix:["",""],
  cases:["{",""],dcases:["{",""],rcases:["","}"],array:["",""],aligned:["",""],align:["",""],"align*":["",""],alignat:["",""],"alignat*":["",""],alignedat:["",""],
  gathered:["",""],gather:["",""],"gather*":["",""],split:["",""],equation:["",""],"equation*":["",""],multline:["",""],"multline*":["",""],eqnarray:["",""],"eqnarray*":["",""],
  subarray:["",""],CD:["",""]};
 const BB={A:"𝔸",B:"𝔹",C:"ℂ",D:"𝔻",E:"𝔼",F:"𝔽",G:"𝔾",H:"ℍ",I:"𝕀",J:"𝕁",K:"𝕂",L:"𝕃",M:"𝕄",N:"ℕ",O:"𝕆",P:"ℙ",Q:"ℚ",R:"ℝ",S:"𝕊",T:"𝕋",U:"𝕌",V:"𝕍",W:"𝕎",X:"𝕏",Y:"𝕐",Z:"ℤ",
  "1":"𝟙","0":"𝟘","2":"𝟚",k:"𝕜"};
 const CAL={A:"𝒜",B:"ℬ",C:"𝒞",D:"𝒟",E:"ℰ",F:"ℱ",G:"𝒢",H:"ℋ",I:"ℐ",J:"𝒥",K:"𝒦",L:"ℒ",M:"ℳ",N:"𝒩",O:"𝒪",P:"𝒫",Q:"𝒬",R:"ℛ",S:"𝒮",T:"𝒯",U:"𝒰",V:"𝒱",W:"𝒲",X:"𝒳",Y:"𝒴",Z:"𝒵"};
 const FRAK={A:"𝔄",B:"𝔅",C:"ℭ",D:"𝔇",E:"𝔈",F:"𝔉",G:"𝔊",H:"ℌ",I:"ℑ",R:"ℜ",S:"𝔖",Z:"ℨ",g:"𝔤",h:"𝔥",s:"𝔰",u:"𝔲",o:"𝔬"};
 const MATH_KNOWN=new Set(["frac","dfrac","tfrac","cfrac","binom","dbinom","tbinom","sqrt","color","textcolor","left","right","middle","begin","end","over","choose",
  "overset","underset","stackrel","overbrace","underbrace","overleftrightarrow","boxed","fbox","not","phantom","hphantom","vphantom","tag","label","xrightarrow","xleftarrow",
  "pmod","bmod","mod","substack","hline","cline","newline","\\","operatornamewithlimits","cancel","bcancel","xcancel","sout",...Object.keys(MATH_SPACE),...MATH_IGNORE,...Object.keys(MATH_FONT)]);
 let mathUnknown=[];
 const MATH_OPS="=+−×·÷≈<>≤≥⩽⩾→←↔⇒⇐⇔⟹⟸⟺⟶⟵↦∈∉∋⊂⊃⊆⊇⊊≠±∓≡≅∼≃∝≪≫∣∥⊥∧∨∪∩∖⊕⊗≺≻≲≳≜≔:";
 const MATH_SERIF='"STIX Two Math","STIX Two Text","Cambria Math","Times New Roman",Georgia,"Songti SC",serif';
 const MATH_SANS='"PingFang SC","Noto Sans CJK SC",sans-serif';
 const MATH_MONO='"SF Mono",Menlo,Consolas,monospace';
 function mathParse(src){
  src=String(src).replace(/([+\-−=])\s*,\s*(?=[A-Za-z0-9\\α-ωΑ-Ω])/g,"$1\\,");
  // A top-level line break (\\ outside any environment) makes the whole formula an aligned block.
  {let depth=0,env=0,brk=false,amp=false;for(let k=0;k<src.length;k++){const ch=src[k];
    if(ch==="\\"){if(src.startsWith("\\begin",k))env++;else if(src.startsWith("\\end",k))env--;else if(src[k+1]==="\\"&&!depth&&!env)brk=true;else if(src[k+1]==="&"){k++;continue;}k++;continue;}
    if(ch==="{")depth++;else if(ch==="}")depth--;else if(ch==="&"&&!depth&&!env)amp=true;}
   if(brk)src=`\\begin{${amp?"aligned":"gathered"}}${src}\\end{${amp?"aligned":"gathered"}}`;}
  let i=0;
  const sym=(v,o={})=>({t:"s",v,...o});
  function item(){
   const ch=src[i];
   if(ch===undefined)return sym("");
   if(ch==="{"){i++;return group("}");}
   if(ch==="'"){i++;let n=1;while(src[i]==="'"){i++;n++;}return {t:"sup",base:sym(""),sup:sym(n===1?"′":n===2?"″":"‴",{up:true,prime:true}),prime:true};}
   if(ch==="~"){i++;return {t:"sp",w:.28};}
   if(ch==="\\"){
    const m=/^\\([a-zA-Z]+\*?|.)/.exec(src.slice(i))||["\\",""];i+=m[0].length;let name=m[1];
    if(name.endsWith("*"))name=name.slice(0,-1);
    if(!/^[\x00-\x7f]/.test(name))return sym(name);                 // "\面积": a stray backslash before a character
    if(name in MATH_SPACE){return {t:"sp",w:MATH_SPACE[name]};}
    if(name==="\\"||name==="newline"||name==="hline"){return {t:"sp",w:0};}
    if(name==="limits"||name==="nolimits"){return {t:"limflag",on:name==="limits"};}
    if(MATH_IGNORE.has(name)){return name.startsWith("big")||name.startsWith("Big")?sym(delim(),{up:true}):{t:"sp",w:0};}
    if(name==="frac"||name==="dfrac"||name==="tfrac"||name==="cfrac"){const a=item(),b=item();return {t:"frac",a,b,small:name==="tfrac"};}
    if(name==="binom"||name==="dbinom"||name==="tbinom"){const a=item(),b=item();return {t:"fence",l:"(",r:")",a:{t:"frac",a,b,noline:true}};}
    if(name==="sqrt"){skipSpace();let idx=null;if(src[i]==="["){i++;idx=group("]");}return {t:"sqrt",a:item(),idx};}
    if(name==="color"){skipSpace();const c=raw();skipSpace();if(src[i]==="{")return {t:"color",c,a:item()};return {t:"color",c,a:group(undefined,true)};}
    if(name==="textcolor"){skipSpace();const c=raw();return {t:"color",c,a:item()};}
    if(name in MATH_FONT){skipSpace();const f=MATH_FONT[name];
     if(f==="rm"&&name!=="mathrm"){const v=raw();return v.includes("$")?group2(v):sym(v,{up:true,text:true});}
     if(name==="operatorname"){const v=raw().replace(/\\/g,"");return sym(v,{up:true,fn:true,limits:false});}
     return {t:"font",f,a:item()};}
    if(name==="operatornamewithlimits"){skipSpace();return sym(raw().replace(/\\/g,""),{up:true,fn:true,limits:true,op:true});}
    if(name==="left"){const l=delim();const a=group("\\right");return {t:"fence",l,r:delim(),a};}
    if(name==="right"){delim();return {t:"sp",w:0};}   // unmatched \right: drop it
    if(name==="middle"){return {t:"mid",v:delim()};}
    if(name==="begin"){skipSpace();return env(raw());}
    if(name==="end"){skipSpace();raw();return {t:"sp",w:0};}
    if(name==="overset"||name==="underset"||name==="stackrel"){const a=item(),b=item();return name==="underset"?{t:"stack",base:b,below:a}:{t:"stack",base:b,above:a};}
    if(name==="overbrace"||name==="underbrace"){return {t:"brace",a:item(),over:name==="overbrace"};}
    if(name==="xrightarrow"||name==="xleftarrow"){skipSpace();if(src[i]==="["){i++;group("]");}const a=item();return {t:"stack",base:sym(name==="xrightarrow"?"⟶":"⟵",{up:true,op:true}),above:a,stretch:true};}
    if(name==="overleftrightarrow"){return {t:"accent",kind:"↔",a:item()};}
    if(name==="cancel"||name==="bcancel"||name==="xcancel"||name==="sout"){return {t:"cancel",kind:name,a:item()};}
    if(name==="boxed"||name==="fbox"){return {t:"box",a:item()};}
    if(name==="phantom"||name==="hphantom"||name==="vphantom"){return {t:"phantom",a:item(),kind:name};}
    if(name==="not"){skipSpace();const a=item();if(a.t==="s"&&a.v)return {...a,v:Array.from(a.v)[0]+"\u0338"+Array.from(a.v).slice(1).join("")};return a;}
    if(name==="tag"||name==="label"){skipSpace();raw();return {t:"sp",w:0};}
    if(name==="pmod"){skipSpace();const a=item();return {t:"g",k:[{t:"sp",w:.5},sym("(",{up:true}),sym("mod",{up:true,fn:true}),{t:"sp",w:.28},a,sym(")",{up:true})]};}
    if(name==="bmod"||name==="mod"){return {t:"g",k:[{t:"sp",w:.28},sym("mod",{up:true,fn:true}),{t:"sp",w:.17}]};}
    if(name==="over"||name==="choose"){return {t:"infix",kind:name};}
    if(name==="substack"){skipSpace();const v=raw();return env("subarray",v);}
    if(MATH_FN.has(name)){return sym(name,{up:true,fn:true,limits:MATH_LIMITS.has(name),op:MATH_LIMITS.has(name)});}
    if(name in MATH_ACCENT){skipSpace();const a=item();const one=a.t==="s"?a:(a.t==="g"&&a.k.length===1&&a.k[0].t==="s"?a.k[0]:null);
     // Drawn accents (combining marks did not render on Greek letters: \hat{\theta} showed a bare θ). Only accents
     // without a drawn form keep the combining character.
     if(one&&Array.from(one.v).length===1&&/^(acute|grave|breve|mathring)$/.test(name))return {...one,v:one.v+MATH_ACCENT[name]};
     return {t:"accent",kind:name,a,skew:!!(one&&!one.up&&Array.from(one.v).length===1)};}
    if(name==="argmax"||name==="argmin"){return sym("arg "+name.slice(3),{up:true,fn:true,limits:true,op:true});}
    if(!(name in MATH_SYM)&&!MATH_KNOWN.has(name))mathUnknown.push(name);
    const v=(name in MATH_SYM)?MATH_SYM[name]:name;
    return sym(v,{up:!/^[a-z]/.test(name)||!(name in MATH_SYM)||!/^[α-ωϵϑϰϖϱςϕ]/.test(v),big:MATH_BIG.has(name),limits:MATH_LIMITS.has(name),op:MATH_BIG.has(name)||MATH_LIMITS.has(name)});
   }
   i++;return sym(ch==="-"?"−":ch==="*"?"∗":ch);
  }
  function skipSpace(){while(src[i]===" "||src[i]==="\n"||src[i]==="\t")i++;}
  function delim(){skipSpace();if(src[i]==="\\"){const m=/^\\([a-zA-Z]+|.)/.exec(src.slice(i));i+=m[0].length;const n=m[1];
   if(n==="{"||n==="}")return n;if(n==="|")return "‖";return n in MATH_SYM?MATH_SYM[n]:"";}
   const ch=src[i]||"";i++;return ch==="."?"":ch==="<"?"⟨":ch===">"?"⟩":ch;}
  function raw(){if(src[i]!=="{"){const ch=src[i]||"";i++;return ch;}let depth=0,out="";for(;i<src.length;i++){const ch=src[i];if(ch==="{"){if(depth++)out+=ch;}else if(ch==="}"){if(--depth===0){i++;break;}out+=ch;}else out+=ch;}return out;}
  // \text{… $x^2$ …}: text with inline math inside.
  function group2(v){const parts=v.split("$"),k=[];parts.forEach((p,j)=>{if(!p)return;k.push(j%2?mathParse(p):sym(p,{up:true,text:true}));});return {t:"g",k};}
  // An environment: body split into rows (\\) and cells (&) at the top level; each cell parsed on its own.
  function env(name,body){
   let cols=null;
   if(body===undefined){
    if(name==="array"||name==="alignat"||name==="alignat*"||name==="alignedat"||name==="subarray"){skipSpace();cols=raw();}
    const start=i;let depth=0,k=i;
    for(;k<src.length;k++){if(src.startsWith("\\begin{",k))depth++;else if(src.startsWith("\\end{",k)){if(!depth)break;depth--;}else if(src[k]==="\\")k++;}
    body=src.slice(start,k);i=k;if(src.startsWith("\\end{",i)){i+=5;while(i<src.length&&src[i]!=="}")i++;i++;}
   }
   if(!(name in MATH_ENV))mathUnknown.push("begin{"+name+"}");
   const rows=[[""]];let depth=0,envd=0;
   for(let k=0;k<body.length;k++){const ch=body[k];
    if(ch==="\\"){if(body.startsWith("\\begin",k))envd++;else if(body.startsWith("\\end",k))envd--;
     if(body[k+1]==="\\"&&!depth&&!envd){rows.push([""]);k++;if(body[k+1]==="["){while(k<body.length&&body[k]!=="]")k++;}continue;}
     rows[rows.length-1][rows[rows.length-1].length-1]+=ch+(body[k+1]||"");k++;continue;}
    if(ch==="{")depth++;else if(ch==="}")depth--;
    if(ch==="&"&&!depth&&!envd){rows[rows.length-1].push("");continue;}
    rows[rows.length-1][rows[rows.length-1].length-1]+=ch;}
   while(rows.length>1&&rows[rows.length-1].every(c=>!c.trim()))rows.pop();
   const hlines=rows.map(r=>/^\s*\\hline/.test(r[0]));
   const cells=rows.map(r=>r.map(c=>{const s=c.replace(/\\hline|\\cline\{[^}]*\}/g,"").trim();return s?mathParse(s):{t:"sp",w:0};}));
   const m=Math.max(...cells.map(r=>r.length));
   let align;
   if(cols)align=Array.from(cols.replace(/[^lcr]/g,"")||"c");
   else if(/^(aligned|align\*?|split|eqnarray\*?|alignat\*?|alignedat)$/.test(name))align=Array.from({length:m},(_,j)=>j%2?"l":"r");
   else if(/cases/.test(name))align=["l","l"];
   else if(/^(gathered|gather\*?|equation\*?|multline\*?|subarray)$/.test(name))align=["c"];
   else align=["c"];
   const [l,r]=MATH_ENV[name]||["",""];
   const vbars=[];if(cols){let j=0;for(const ch of cols){if(ch==="|")vbars.push(j);else if("lcr".includes(ch))j++;}}
   return {t:"table",rows:cells,align,l,r,kind:name,hlines,vbars,small:name==="smallmatrix"||name==="subarray",
           tight:/^(aligned|align\*?|split|eqnarray\*?|alignat\*?|alignedat)$/.test(name),cases:/cases/.test(name)};
  }
  function group(stop,toEnd){
   const k=[];
   while(i<src.length){
    const ch=src[i];
    if(!toEnd&&(stop&&stop.length>1?src.startsWith(stop,i):ch===stop)){i+=stop.length;break;}
    if(toEnd&&ch==="}")break;
    if(ch==="^"||ch==="_"){i++;skipSpace();const arg=item();let base=k.pop()||sym("");
     if(base.t==="sup"&&base.prime&&ch==="^"){base={...base,sup:{t:"g",k:[base.sup,arg]}};k.push(base);continue;}
     if(base.limits||base.t==="brace"){const key=ch==="^"?"above":"below";
      if(base.t==="lim2"){base[key]=arg;k.push(base);continue;}
      k.push(base.t==="brace"?{...base,[base.over?"above":"below"]:arg}:{t:"lim2",base,[key]:arg});continue;}
     if(base.t==="lim2"){base[ch==="^"?"above":"below"]=arg;k.push(base);continue;}
     if(ch==="^"&&base.t==="sub"&&!base.sup){base.sup=arg;k.push(base);}else if(ch==="_"&&base.t==="sup"&&!base.sub){base.sub=arg;k.push(base);}
     else k.push(ch==="^"?{t:"sup",base,sup:arg}:{t:"sub",base,sub:arg});continue;}
    if(ch===" "||ch==="\n"||ch==="\t"){i++;continue;}
    const node=item();
    if(node.t==="limflag"){const prev=k[k.length-1];if(prev&&prev.t==="s")prev.limits=node.on;continue;}
    // A sign at the start, after a relation/operator or an opening delimiter is unary: no operator spacing ("= −2", "(−x)").
    if(node.t==="s"&&(node.v==="−"||node.v==="+"||node.v==="±"||node.v==="∓")){const prev=k[k.length-1];
     if(!prev||(prev.t==="s"&&(MATH_OPS.includes(prev.v)||/^[(\[{,|⟨]$/.test(prev.v)))||prev.t==="sp")node.unary=true;}
    k.push(node);
   }
   // {a \over b}, {n \choose k}
   const at=k.findIndex(n=>n.t==="infix");
   if(at>=0){const a={t:"g",k:k.slice(0,at)},b={t:"g",k:k.slice(at+1)};const f={t:"frac",a,b,noline:k[at].kind==="choose"};
    return k[at].kind==="choose"?{t:"fence",l:"(",r:")",a:f}:f;}
   return {t:"g",k};
  }
  return group(undefined);
 }
 // A delimiter drawn as a path from top to bottom (tall fences, matrices): ( ) [ ] { } | ‖ ⟨ ⟩ ⌊ ⌋ ⌈ ⌉.
 function drawDelim(c,ch,x,y0,y1,w,col,lw){
  if(!ch||suppressText)return;
  const h=y1-y0,m=(y0+y1)/2;c.save();c.strokeStyle=col;c.lineWidth=lw;c.lineCap="round";c.lineJoin="round";c.beginPath();
  const L=x,R=x+w;
  switch(ch){
   case"(":c.moveTo(R,y0);c.quadraticCurveTo(L-w*.2,m,R,y1);break;
   case")":c.moveTo(L,y0);c.quadraticCurveTo(R+w*.2,m,L,y1);break;
   case"[":c.moveTo(R,y0);c.lineTo(L+lw,y0);c.lineTo(L+lw,y1);c.lineTo(R,y1);break;
   case"]":c.moveTo(L,y0);c.lineTo(R-lw,y0);c.lineTo(R-lw,y1);c.lineTo(L,y1);break;
   case"⌊":c.moveTo(L+lw,y0);c.lineTo(L+lw,y1);c.lineTo(R,y1);break;
   case"⌋":c.moveTo(R-lw,y0);c.lineTo(R-lw,y1);c.lineTo(L,y1);break;
   case"⌈":c.moveTo(R,y0);c.lineTo(L+lw,y0);c.lineTo(L+lw,y1);break;
   case"⌉":c.moveTo(L,y0);c.lineTo(R-lw,y0);c.lineTo(R-lw,y1);break;
   case"{":{const a=L+w*.5;c.moveTo(R,y0);c.quadraticCurveTo(a,y0,a,y0+h*.2);c.lineTo(a,m-h*.06);c.quadraticCurveTo(a,m,L,m);c.quadraticCurveTo(a,m,a,m+h*.06);c.lineTo(a,y1-h*.2);c.quadraticCurveTo(a,y1,R,y1);break;}
   case"}":{const a=L+w*.5;c.moveTo(L,y0);c.quadraticCurveTo(a,y0,a,y0+h*.2);c.lineTo(a,m-h*.06);c.quadraticCurveTo(a,m,R,m);c.quadraticCurveTo(a,m,a,m+h*.06);c.lineTo(a,y1-h*.2);c.quadraticCurveTo(a,y1,L,y1);break;}
   case"|":case"∣":c.moveTo(x+w/2,y0);c.lineTo(x+w/2,y1);break;
   case"‖":c.moveTo(x+w*.3,y0);c.lineTo(x+w*.3,y1);c.moveTo(x+w*.7,y0);c.lineTo(x+w*.7,y1);break;
   case"⟨":c.moveTo(R,y0);c.lineTo(L,m);c.lineTo(R,y1);break;
   case"⟩":c.moveTo(L,y0);c.lineTo(R,m);c.lineTo(L,y1);break;
   case"/":c.moveTo(R,y0);c.lineTo(L,y1);break;
   case"∖":c.moveTo(L,y0);c.lineTo(R,y1);break;
   case"↑":case"↓":c.moveTo(x+w/2,y0);c.lineTo(x+w/2,y1);break;
  }
  c.stroke();c.restore();
 }
 const delimW=(ch,h,size)=>!ch?0:(ch==="|"||ch==="∣")?size*.22:ch==="‖"?size*.34:Math.min(size*.55,Math.max(size*.28,h*.12));
 function mathLayout(n,size,color,level=0){
  const asc=size*.72,desc=size*.24,axis=size*.27,lw=Math.max(1.2,size/18);
  if(!n)return {w:0,a:0,d:0,draw(){}};
  if(n.t==="sp")return {w:n.w*size,a:0,d:0,draw(){}};
  if(n.t==="s"){
   const parts=[];let w=0;const big=n.big&&level===0,fs=big?size*1.35:size;
   for(const ch of Array.from(n.v)){
    if(/[\u0300-\u036f\u20d0-\u20ff]/.test(ch)&&parts.length){parts[parts.length-1].ch+=ch;continue;}
    const cjk=/[　-鿿＀-￯]/.test(ch),italic=!n.up&&!n.font&&/[A-Za-zα-ωϵϑϰϖϱςϕ]/.test(ch);
    const fam=n.font==="tt"?MATH_MONO:n.font==="sf"||cjk?MATH_SANS:MATH_SERIF;
    const font=(n.font==="bold"?"bold ":"")+(italic||n.font==="it"?"italic ":"")+fs+"px "+fam;
    // Binary/relational operators get space only on the main line, not inside scripts.
    ctx.font=font;const cw=ctx.measureText(ch).width,pad=!n.text&&!n.unary&&MATH_OPS.includes(ch)&&level===0?size*.22:0;
    parts.push({ch,font,x:w+pad,dy:big?size*.12:0});w+=cw+2*pad+(italic?size*.03:0);
   }
   if(n.fn)w+=size*.16;   // thin space after a named operator (det A, sin x, max f)
   return {w,trail:n.fn?size*.16:0,a:big?asc*1.25:asc,d:big?desc*1.6:desc,draw(c,x,y,col){for(const q of parts){c.font=q.font;c.fillStyle=col;c.fillText(q.ch,x+q.x,y+q.dy);}}};
  }
  if(n.t==="font"){
   // \mathbb / \mathcal / \mathfrak map letters; bold, upright, sans and mono change the face.
   const map=n.f==="bb"?BB:n.f==="cal"?CAL:n.f==="frak"?FRAK:null;
   const walk=x=>!x||typeof x!=="object"?x:x.t==="s"?(map?{...x,v:Array.from(x.v).map(ch=>map[ch]||ch).join(""),up:true}:{...x,font:n.f==="rm"||n.f==="op"?undefined:n.f,up:(n.f==="rm"||n.f==="op"||n.f==="bold")?true:x.up}):
    Array.isArray(x)?x.map(walk):Object.fromEntries(Object.entries(x).map(([k,v])=>[k,k==="t"||k==="kind"?v:walk(v)]));
   return mathLayout(walk(n.a),size,color,level);
  }
  if(n.t==="g"){
   const kids=n.k.map(k=>mathLayout(k,size,color,level));let w=0,a=0,d=0;const xs=[];
   // thin space before a named operator that follows something (p_i log p_i)
   kids.forEach((k,j)=>{if(j>0&&n.k[j].t==="s"&&n.k[j].fn&&!(n.k[j-1].t==="sp"))w+=size*.12;xs.push(w);w+=k.w;a=Math.max(a,k.a);d=Math.max(d,k.d);});
   // \middle| inside a fence: stretch to the group's height.
   n.k.forEach((k,j)=>{if(k.t==="mid")kids[j].stretch=[a,d];});
   return {w,a,d,draw(c,x,y,col){kids.forEach((k,j)=>k.draw(c,x+xs[j],y,col));}};
  }
  if(n.t==="mid"){const box={w:size*.35,a:asc,d:desc,stretch:null,draw(c,x,y,col){const [a,d]=box.stretch||[asc,desc];drawDelim(c,n.v,x+size*.05,y-a,y+d,size*.25,col,lw);}};return box;}
  if(n.t==="color"){const pal=standard.palette,col=pal[n.c]||n.c;const inner=mathLayout(n.a,size,col,level);return {...inner,draw(c,x,y){inner.draw(c,x,y,col);}};}
  if(n.t==="sup"||n.t==="sub"){
   const base=mathLayout(n.base,size,color,level),small=Math.max(10,size*.68);
   const up=n.sup?mathLayout(n.sup,n.prime&&n.sup.t==="s"?size*.9:small,color,level+1):null,dn=n.sub?mathLayout(n.sub,small,color,level+1):null;
   const rise=n.prime?size*.08:Math.max(size*.42,base.a-small*.45),drop=Math.max(size*.2,base.d-small*.2),gap=size*.04;
   // A named operator's thin space goes after its scripts (sin²θ, log₂8), not between the name and the script.
   const tb=base.trail||0,sx=base.w-tb+gap,w=sx+Math.max(up?up.w:0,dn?dn.w:0)+tb;
   return {w,trail:tb,a:Math.max(base.a,up?rise+up.a:0),d:Math.max(base.d,dn?drop+dn.d:0),
    draw(c,x,y,col){base.draw(c,x,y,col);if(up)up.draw(c,x+sx,y-rise,col);if(dn)dn.draw(c,x+sx,y+drop,col);}};
  }
  if(n.t==="lim2"){
   // Limits above and below (∑, ∏, lim, max …).
   const base=mathLayout(n.base,size,color,level),small=Math.max(10,size*.62);
   const up=n.above?mathLayout(n.above,small,color,level+1):null,dn=n.below?mathLayout(n.below,small,color,level+1):null,gap=size*.08;
   const w=Math.max(base.w,up?up.w:0,dn?dn.w:0)+size*.1,after=0;
   return {w:w+after,a:base.a+(up?gap+up.d+up.a:0),d:base.d+(dn?gap+dn.a+dn.d:0),
    draw(c,x,y,col){base.draw(c,x+(w-base.w)/2,y,col);if(up)up.draw(c,x+(w-up.w)/2,y-base.a-gap-up.d,col);if(dn)dn.draw(c,x+(w-dn.w)/2,y+base.d+gap+dn.a,col);}};
  }
  if(n.t==="stack"){
   const base=mathLayout(n.base,size,color,level),small=Math.max(10,size*.62);
   const up=n.above?mathLayout(n.above,small,color,level+1):null,dn=n.below?mathLayout(n.below,small,color,level+1):null,gap=size*.06;
   let bw=base.w;if(n.stretch)bw=Math.max(base.w,(up?up.w:0)+size*.5);
   const w=Math.max(bw,up?up.w:0,dn?dn.w:0);
   return {w,a:base.a+(up?gap+up.d+up.a:0)-(up&&n.stretch?size*.2:0),d:base.d+(dn?gap+dn.a+dn.d:0),
    draw(c,x,y,col){
     if(n.stretch&&!suppressText){c.save();c.strokeStyle=col;c.fillStyle=col;c.lineWidth=lw;const yy=y-axis,x0=x+size*.08,x1=x+w-size*.08;
      c.beginPath();c.moveTo(x0,yy);c.lineTo(x1,yy);c.stroke();c.beginPath();const left=n.base.v==="⟵";const tip=left?x0:x1,s=left?1:-1;
      c.moveTo(tip,yy);c.lineTo(tip+s*size*.22,yy-size*.12);c.lineTo(tip+s*size*.22,yy+size*.12);c.closePath();c.fill();c.restore();}
     else base.draw(c,x+(w-base.w)/2,y,col);
     if(up)up.draw(c,x+(w-up.w)/2,y-base.a-gap-up.d+(n.stretch?size*.2:0),col);if(dn)dn.draw(c,x+(w-dn.w)/2,y+base.d+gap+dn.a,col);}};
  }
  if(n.t==="accent"){
   // An accent over (or a line under) a whole group: drawn, not a combining character.
   const inner=mathLayout(n.a,size,color,level),under=n.kind==="underline",room=size*.22;
   return {w:inner.w,a:inner.a+(under?0:room),d:inner.d+(under?size*.12:0),
    draw(c,x,y,col){inner.draw(c,x,y,col);if(suppressText)return;c.save();c.strokeStyle=col;c.fillStyle=col;c.lineWidth=lw;c.lineCap="round";c.beginPath();
     const sk=n.skew?size*.07:0,half=Math.max(size*.2,(inner.w-size*.08)/2),cx=x+inner.w/2+sk;
     const top=y-inner.a-room*.45,x0=cx-half,x1=cx+half,mid=cx;
     if(under){const yy=y+inner.d+size*.06;c.moveTo(x0,yy);c.lineTo(x1,yy);}
     else if(n.kind==="hat"||n.kind==="widehat"||n.kind==="check"){const s=n.kind==="check"?1:-1;c.moveTo(x0,top+room*.25);c.lineTo(mid,top+room*.25+s*room*.45);c.lineTo(x1,top+room*.25);}
     else if(n.kind==="tilde"||n.kind==="widetilde"){c.moveTo(x0,top+room*.2);c.bezierCurveTo(x0+(x1-x0)*.3,top-room*.4,x0+(x1-x0)*.7,top+room*.8,x1,top);}
     else if(n.kind==="dot"||n.kind==="ddot"||n.kind==="dddot"){const k=n.kind==="dot"?1:n.kind==="ddot"?2:3;for(let j=0;j<k;j++){c.moveTo(mid+(j-(k-1)/2)*size*.18+size*.04,top);c.arc(mid+(j-(k-1)/2)*size*.18,top,size*.04,0,7);}}
     else{c.moveTo(x0,top);c.lineTo(x1,top);
      if(n.kind==="vec"||n.kind==="overrightarrow"||n.kind==="↔"){c.moveTo(x1-size*.14,top-size*.08);c.lineTo(x1,top);c.lineTo(x1-size*.14,top+size*.08);}
      if(n.kind==="overleftarrow"||n.kind==="↔"){c.moveTo(x0+size*.14,top-size*.08);c.lineTo(x0,top);c.lineTo(x0+size*.14,top+size*.08);}}
     c.stroke();c.restore();}};
  }
  if(n.t==="brace"){
   // \overbrace{…}^{label}, \underbrace{…}_{label}
   const inner=mathLayout(n.a,size,color,level),lab=(n.over?n.above:n.below),L=lab?mathLayout(lab,Math.max(10,size*.62),color,level+1):null,bh=size*.32,gap=size*.06;
   const w=Math.max(inner.w,L?L.w:0),ox=(w-inner.w)/2;
   return {w,a:inner.a+(n.over?gap+bh+(L?L.a+L.d+gap:0):0),d:inner.d+(n.over?0:gap+bh+(L?L.a+L.d+gap:0)),
    draw(c,x,y,col){inner.draw(c,x+ox,y,col);
     const y0=n.over?y-inner.a-gap:y+inner.d+gap,s=n.over?-1:1,x0=x+ox,x1=x+ox+inner.w,m=(x0+x1)/2;
     if(!suppressText){c.save();c.strokeStyle=col;c.lineWidth=lw;c.lineJoin="round";c.beginPath();c.moveTo(x0,y0);c.quadraticCurveTo(x0,y0+s*bh*.5,x0+bh*.5,y0+s*bh*.5);
      c.lineTo(m-bh*.5,y0+s*bh*.5);c.quadraticCurveTo(m,y0+s*bh*.5,m,y0+s*bh);c.quadraticCurveTo(m,y0+s*bh*.5,m+bh*.5,y0+s*bh*.5);c.lineTo(x1-bh*.5,y0+s*bh*.5);
      c.quadraticCurveTo(x1,y0+s*bh*.5,x1,y0);c.stroke();c.restore();}
     if(L)L.draw(c,x+(w-L.w)/2,n.over?y0-bh-gap-L.d:y0+bh+gap+L.a,col);}};
  }
  if(n.t==="cancel"){const inner=mathLayout(n.a,size,color,level);return {...inner,draw(c,x,y,col){inner.draw(c,x,y,col);if(suppressText)return;c.save();c.strokeStyle=col;c.lineWidth=lw;c.beginPath();
   const t=y-inner.a,b=y+inner.d;if(n.kind==="sout"){c.moveTo(x,y-axis);c.lineTo(x+inner.w,y-axis);}else{if(n.kind!=="bcancel"){c.moveTo(x,b);c.lineTo(x+inner.w,t);}if(n.kind!=="cancel"){c.moveTo(x,t);c.lineTo(x+inner.w,b);}}c.stroke();c.restore();}};}
  if(n.t==="box"){const inner=mathLayout(n.a,size,color,level),p=size*.18;return {w:inner.w+2*p,a:inner.a+p,d:inner.d+p,draw(c,x,y,col){inner.draw(c,x+p,y,col);if(suppressText)return;c.save();c.strokeStyle=col;c.lineWidth=lw;c.strokeRect(x+lw/2,y-inner.a-p,inner.w+2*p-lw,inner.a+inner.d+2*p);c.restore();}};}
  if(n.t==="phantom"){const inner=mathLayout(n.a,size,color,level);return {w:n.kind==="vphantom"?0:inner.w,a:n.kind==="hphantom"?0:inner.a,d:n.kind==="hphantom"?0:inner.d,draw(){}};}
  if(n.t==="frac"){
   const s2=Math.max(12,size*(n.small?.7:.82)),A2=mathLayout(n.a,s2,color,level+1),B2=mathLayout(n.b,s2,color,level+1),w=Math.max(A2.w,B2.w)+size*.3,gap=size*.14;
   return {w,a:axis+gap+A2.d+A2.a,d:-axis+gap+B2.a+B2.d,
    draw(c,x,y,col){A2.draw(c,x+(w-A2.w)/2,y-axis-gap-A2.d,col);B2.draw(c,x+(w-B2.w)/2,y-axis+gap+B2.a,col);
     if(!suppressText&&!n.noline){c.save();c.strokeStyle=col;c.lineWidth=lw;c.beginPath();c.moveTo(x+size*.05,y-axis);c.lineTo(x+w-size*.05,y-axis);c.stroke();c.restore();}}};
  }
  if(n.t==="sqrt"){
   const inner=mathLayout(n.a,size,color,level),top=inner.a+size*.12,ix=n.idx?mathLayout(n.idx,Math.max(9,size*.5),color,level+2):null;
   const lead=ix?Math.max(0,ix.w-size*.25):0,sw=size*.55;
   return {w:lead+sw+inner.w+size*.08,a:Math.max(top+size*.06,ix?size*.36+ix.a+ix.d:0),d:inner.d,
    draw(c,x,y,col){const X=x+lead;inner.draw(c,X+sw,y,col);if(ix)ix.draw(c,x,y-size*.36,col);
     if(!suppressText){c.save();c.strokeStyle=col;c.lineWidth=lw;c.lineJoin="round";c.beginPath();
      c.moveTo(X+size*.02,y-size*.28);c.lineTo(X+size*.14,y-size*.36);c.lineTo(X+size*.3,y+inner.d*.8);c.lineTo(X+sw-size*.04,y-top);c.lineTo(X+sw+inner.w+size*.06,y-top);c.stroke();c.restore();}}};
  }
  if(n.t==="fence"){
   const inner=mathLayout(n.a,size,color,level),h=inner.a+inner.d;
   if(h<=size*1.15){
    // Short content: delimiter glyphs read best.
    const fs=size,mid=(inner.a-inner.d)/2,piece=ch=>{if(!ch)return {w:0,draw(){}};ctx.font=fs+"px "+MATH_SERIF;const w=ctx.measureText(ch).width;
     return {w,draw(c,x,y,col){if(suppressText)return;c.save();c.font=fs+"px "+MATH_SERIF;c.fillStyle=col;c.textBaseline="middle";c.fillText(ch,x,y-mid-fs*.04);c.restore();}};};
    const L=piece(n.l),R=piece(n.r),pad=size*.04;
    return {w:L.w+pad+inner.w+pad+R.w,a:Math.max(inner.a,asc),d:Math.max(inner.d,desc),
     draw(c,x,y,col){L.draw(c,x,y,col);R.draw(c,x+L.w+pad+inner.w+pad,y,col);inner.draw(c,x+L.w+pad,y,col);}};
   }
   // Tall content (fractions, matrices, sums with limits): delimiters drawn to its full height.
   const ext=size*.08,lw_=delimW(n.l,h,size),rw=delimW(n.r,h,size),pad=size*.08;
   return {w:lw_+pad+inner.w+pad+rw,a:inner.a+ext,d:inner.d+ext,
    draw(c,x,y,col){drawDelim(c,n.l,x,y-inner.a-ext,y+inner.d+ext,lw_,col,lw);inner.draw(c,x+lw_+pad,y,col);drawDelim(c,n.r,x+lw_+pad+inner.w+pad,y-inner.a-ext,y+inner.d+ext,rw,col,lw);}};
  }
  if(n.t==="table"){
   const cs=n.small?Math.max(10,size*.7):size,cells=n.rows.map(r=>r.map(x=>mathLayout(x,cs,color,level+(n.small?1:0))));
   const m=Math.max(...cells.map(r=>r.length)),al=j=>n.align[Math.min(j,n.align.length-1)]||"c";
   const colW=Array.from({length:m},(_,j)=>Math.max(0,...cells.map(r=>r[j]?r[j].w:0)));
   const rowA=cells.map(r=>Math.max(cs*.72,...r.map(x=>x.a))),rowD=cells.map(r=>Math.max(cs*.24,...r.map(x=>x.d)));
   const rg=cs*(n.small?.2:.32),gap=j=>j===0?0:n.tight?(j%2?cs*.1:cs*1.0):n.cases?cs*1.0:cs*.8;
   const xs=[];let W=0;colW.forEach((w,j)=>{W+=gap(j);xs.push(W);W+=w;});
   const H=rowA.reduce((s,a,j)=>s+a+rowD[j],0)+rg*(cells.length-1);
   const lw_=delimW(n.l,H,size),rw=delimW(n.r,H,size),pad=(n.l||n.r)?size*.18:0,ext=size*.06;
   const top=axis+H/2;   // the block is centred on the math axis
   return {w:lw_+pad+W+pad+rw,a:top+(n.l||n.r?ext:0),d:H-top+(n.l||n.r?ext:0),
    draw(c,x,y,col){
     drawDelim(c,n.l,x,y-top-ext,y-top+H+ext,lw_,col,lw);
     let yy=y-top;const x0=x+lw_+pad;
     const rule=(ax,ay,bx,by)=>{if(suppressText)return;c.save();c.strokeStyle=col;c.lineWidth=Math.max(1,lw*.7);c.beginPath();c.moveTo(ax,ay);c.lineTo(bx,by);c.stroke();c.restore();};
     (n.vbars||[]).forEach(j=>{const vx=j<=0?x0-cs*.25:j>=m?x0+W+cs*.25:x0+xs[j]-gap(j)/2;rule(vx,y-top,vx,y-top+H);});
     cells.forEach((r,i)=>{if((n.hlines||[])[i]&&i>0)rule(x0-cs*.2,yy-rg/2,x0+W+cs*.2,yy-rg/2);yy+=rowA[i];r.forEach((cell,j)=>{const a=al(j),cx=x0+xs[j]+(a==="r"?colW[j]-cell.w:a==="c"?(colW[j]-cell.w)/2:0);cell.draw(c,cx,yy,col);});yy+=rowD[i]+rg;});
     drawDelim(c,n.r,x0+W+pad,y-top-ext,y-top+H+ext,rw,col,lw);}};
  }
  return {w:0,a:0,d:0,draw(){}};
 }
 const MATH_REL="=<>≤≥⩽⩾≈≠→←↔⇒⇐⇔⟹⟸⟺⟶⟵↦≡≅∼≃∝∈∉⊂⊆";
 function plainOf(n){
  // A readable plain version for layout records and logs (no TeX markup), from the parse tree.
  if(!n)return "";
  switch(n.t){
   case"s":return MATH_REL.includes(n.v)?" "+n.v+" ":n.fn?n.v+" ":n.v;case"sp":return n.w>=.25?" ":"";case"g":return n.k.map(plainOf).join("");
   case"font":case"color":case"accent":case"cancel":case"box":return plainOf(n.a)+(n.t==="accent"&&n.kind!=="underline"&&n.kind!=="overline"?(MATH_ACCENT[n.kind]||""):"");
   case"phantom":return "";case"mid":return n.v;
   case"sup":return plainOf(n.base)+(n.prime?plainOf(n.sup):"^"+wrap(n.sup))+(n.sub?"_"+wrap(n.sub):"");
   case"sub":return plainOf(n.base)+"_"+wrap(n.sub)+(n.sup?"^"+wrap(n.sup):"");
   case"lim2":return plainOf(n.base)+(n.below?"_"+wrap(n.below):"")+(n.above?"^"+wrap(n.above):"");
   case"stack":return (n.above?wrap(n.above)+" ":"")+plainOf(n.base)+(n.below?" "+wrap(n.below):"");
   case"brace":return plainOf(n.a)+((n.above||n.below)?" ("+plainOf(n.above||n.below)+")":"");
   case"frac":return n.noline?plainOf(n.a)+","+plainOf(n.b):"("+plainOf(n.a)+")/("+plainOf(n.b)+")";
   case"sqrt":return (n.idx?plainOf(n.idx):"")+"√("+plainOf(n.a)+")";
   case"fence":return (n.l||"")+plainOf(n.a)+(n.r||"");
   case"table":return (n.l||"")+n.rows.map(r=>r.map(plainOf).join(n.tight?"":" ")).join("; ")+(n.r||"");
  }
  return "";
 }
 function wrap(n){const s=plainOf(n);return Array.from(s).length>1?"("+s+")":s;}
 function plainMath(src){
  const saved=mathUnknown;try{return pretty(plainOf(mathParse(String(src)))).replace(/−/g,"-").replace(/\s+/g," ").trim();}finally{mathUnknown=saved;}
 }
 // A.math(ctx, "N(\\varepsilon) \\approx \\varepsilon^{-d}", x, y, size, color, align): typeset formula, one layout label.
 function math(c,src,x,y,size=26,color=null,align="left"){
  if(!src)return null;color=palColor(color,standard.palette.ink);
  if(!Number.isFinite(x)||!Number.isFinite(y)||!Number.isFinite(size))throw new Error(`A.math("${String(src).slice(0,30)}") was placed at x=${x}, y=${y}, size=${size}: a value you passed is undefined or NaN — use real numbers`);
  mathUnknown=[];let box=mathLayout(mathParse(String(src)),size,color);const unknown=[...new Set(mathUnknown)];
  // v4 audit T4: a formula whose layout came out non-numeric crashed the label checks ("getImageData … not of type 'long'", 13 renders).
  if(!Number.isFinite(box.w)||!Number.isFinite(box.a)||!Number.isFinite(box.d))throw new Error(`A.math("${String(src).slice(0,30)}") could not be laid out${unknown.length?` (unsupported: ${unknown.join(", ")})`:""}; check the formula for unbalanced braces or an unknown environment (see A.math in component_api)`);
  let left=align==="center"?x-box.w/2:align==="right"||align==="end"?x-box.w:x;
  // Auto-fit like A.text (smoke v5 11-05: s2 had 15 versions with a formula crossing the safe area): shrink a formula wider
  // than the stage (not below note_min), then move it inside; the change is recorded on the label for render_preview.
  let fitted=null;
  if(!measuringStageFit){const safe=sceneArea(),tr0=c.getTransform(),room=safe[2]-safe[0]-8,floor=standard.type.note_min||18,orig=size;
   const dev=()=>{const q=[[left,y-box.a],[left+box.w,y+box.d]].map(([px,py])=>new DOMPoint(px,py).matrixTransform(tr0));
    return [Math.min(q[0].x,q[1].x),Math.min(q[0].y,q[1].y),Math.max(q[0].x,q[1].x),Math.max(q[0].y,q[1].y)];};
   let b=dev();
   if(b[2]-b[0]>room&&size>floor){size=Math.max(floor,size*room/(b[2]-b[0]));mathUnknown=[];box=mathLayout(mathParse(String(src)),size,color);
    left=align==="center"?x-box.w/2:align==="right"||align==="end"?x-box.w:x;b=dev();}
   const dx=b[0]<safe[0]?safe[0]-b[0]+1:b[2]>safe[2]?safe[2]-b[2]-1:0,dy=b[1]<safe[1]?safe[1]-b[1]+1:b[3]>safe[3]?safe[3]-b[3]-1:0;
   if((dx||dy)&&b[2]-b[0]<=room+8){const inv=tr0.inverse(),o=new DOMPoint(0,0).matrixTransform(inv),q=new DOMPoint(dx,dy).matrixTransform(inv);left+=q.x-o.x;y+=q.y-o.y;}
   if(dx||dy||size!==orig)fitted={moved:[Math.round(dx),Math.round(dy)],size_from:orig!==size?orig:undefined,size:Math.round(size)};
   const sh=noAvoid?null:avoidShift(dev(),c.globalAlpha);
   if(sh&&(Math.abs(sh[0])>.5||Math.abs(sh[1])>.5)){const inv=tr0.inverse(),o=new DOMPoint(0,0).matrixTransform(inv),q=new DOMPoint(sh[0],sh[1]).matrixTransform(inv);left+=q.x-o.x;y+=q.y-o.y;
    fitted={...(fitted||{}),avoided:sh[2],shift:[Math.round(sh[0]),Math.round(sh[1])]};}}
  c.save();c.textAlign="left";c.textBaseline="alphabetic";
  if(!suppressText){if(regionScan)quiet(()=>box.draw(c,left,y,color));else box.draw(c,left,y,color);}
  const tr=c.getTransform(),pts=[[left,y-box.a],[left+box.w,y-box.a],[left,y+box.d],[left+box.w,y+box.d]].map(([px,py])=>new DOMPoint(px,py).matrixTransform(tr));
  const scale=Math.min(Math.hypot(tr.a,tr.b),Math.hypot(tr.c,tr.d));
  labels.push({text:plainMath(src),x:left,y,width:box.w,size,align:"left",alpha:c.globalAlpha,scale,color,role:"math",tex:String(src),unknown,
   bounds:[Math.min(...pts.map(p=>p.x)),Math.min(...pts.map(p=>p.y)),Math.max(...pts.map(p=>p.x)),Math.max(...pts.map(p=>p.y))],...(fitted?{fitted}:{})});
  c.restore();
  return {left,right:left+box.w,top:y-box.a,bottom:y+box.d,width:box.w,height:box.a+box.d,baseline:y};
 }
 // Superscript/subscript digits for subtitles and plain labels: ε^(-d) → ε⁻ᵈ, 2^d → 2ᵈ, x_1 → x₁.
 const SUP={"0":"⁰","1":"¹","2":"²","3":"³","4":"⁴","5":"⁵","6":"⁶","7":"⁷","8":"⁸","9":"⁹","+":"⁺","-":"⁻","−":"⁻","=":"⁼","(":"⁽",")":"⁾","n":"ⁿ","i":"ⁱ","d":"ᵈ","k":"ᵏ","m":"ᵐ","x":"ˣ","a":"ᵃ","b":"ᵇ","c":"ᶜ","e":"ᵉ","t":"ᵗ","s":"ˢ","p":"ᵖ"};
 const SUB={"0":"₀","1":"₁","2":"₂","3":"₃","4":"₄","5":"₅","6":"₆","7":"₇","8":"₈","9":"₉","+":"₊","-":"₋","−":"₋","=":"₌","(":"₍",")":"₎","i":"ᵢ","j":"ⱼ","n":"ₙ","k":"ₖ","x":"ₓ","a":"ₐ","e":"ₑ","h":"ₕ","l":"ₗ","m":"ₘ","o":"ₒ","p":"ₚ","r":"ᵣ","s":"ₛ","t":"ₜ","u":"ᵤ","v":"ᵥ"};
 function pretty(s){
  const conv=(body,map)=>Array.from(body).every(ch=>ch in map)?Array.from(body).map(ch=>map[ch]).join(""):null;
  return String(s).replace(/\\%/g,"%").replace(/([\^_])(\{([^{}]+)\}|\(([^()]+)\)|([0-9A-Za-z+\-−]))/g,(m,op,_g,a,b,cch)=>{const body=a??b??cch;const r=conv(body,op==="^"?SUP:SUB);return r??m;});
 }
 // A.heading(ctx, title, eyebrow): eyebrow in wide-tracked small caps (accent), serif title, short accent rule.
 function heading(c,title,eyebrow=""){
  eyebrow=String(eyebrow||"").replace(/^\s*s\d+\s*[·•:\-—]\s*/i,"").replace(/\b(3\s*blue\s*1\s*brown|3b1b|code2video)\b/gi,"WESMARTFLOW").trim();
  const pal=standard.palette,x=REGION.heading[0],ty=standard.type;lastHeading=[title,eyebrow];
  headingDrawn=false;noAvoid=true;
  const hideInk=measuringStageFit;
  if(hideInk)inkOff++;
  c.save();c.setTransform(1,0,0,1,0,0);
  try{
   if(eyebrow){
    if(!suppressText){
     c.save();c.fillStyle=pal.sun;rr(c,x,53,3.5,14,2);
     if(regionScan)quiet(()=>c.fill());else c.fill();
     c.restore();
    }
    c.save();c.letterSpacing="2.4px";const ne=labels.length;
    try{text(c,String(eyebrow).toUpperCase(),x+12,60,ty.eyebrow_size||14,pal.sun,"left","eyebrow",600);if(labels.length>ne){labels[labels.length-1].role="eyebrow";labels[labels.length-1].isHeading=true;}}finally{c.restore();}
   }
   const nt=labels.length;
   text(c,title,x,eyebrow?102:78,ty.title||34,pal.ink,"left","display",600);
   if(labels.length>nt)labels[labels.length-1].isHeading=true;
  }finally{c.restore();if(hideInk)inkOff--;noAvoid=false;headingDrawn=true;}
 }
 // Cubic ease in-out (0..1).
 const ease=q=>{q=clamp(q);return q<.5?4*q*q*q:1-Math.pow(-2*q+2,3)/2;};
 // A.hairline: 1px guide/tick/divider in the theme's hair colour.
 function hairline(c,x,y,xx,yy,alpha=1){line(c,x,y,xx,yy,standard.palette.hair||standard.palette.muted,1,alpha);}
 // A.glowLine: the hero stroke (a needle, a ray, a trajectory). Light core on dark themes, a soft halo on light ones.
 function glowLine(c,x,y,xx,yy,color,width=3,alpha=1){color=palColor(color,standard.palette.sun);const dark=standard.theme==="dark";c.save();c.globalAlpha*=alpha;c.lineCap="round";c.strokeStyle=color;
  c.shadowColor=color;c.shadowBlur=dark?16:5;c.lineWidth=width;c.beginPath();c.moveTo(x,y);c.lineTo(xx,yy);c.stroke();c.shadowBlur=0;
  if(dark){c.lineWidth=width*.45;c.strokeStyle="#FFF6E2";c.globalAlpha*=.8;c.stroke();}c.restore();}
 // A.light(ctx, path, color, alpha): fill a path so overlaps add up (light on dark, ink on paper). path(ctx) builds the path.
 function light(c,path,color,alpha=.18){c.save();c.globalCompositeOperation=standard.theme==="dark"?"lighter":"multiply";c.globalAlpha*=alpha;c.fillStyle=color;c.beginPath();path(c);c.fill();c.restore();}
 // A.backdrop(ctx, {gradient, grain, vignette}): the film's background in its theme; call first in draw.
 let grainCanvas=null;
 // Title band guard (11-08, admin; maths batch: figures entered the title band in up to 80% of renders of a shot): after the
 // scene is drawn, the band is repainted with the backdrop and the title, so in the film a figure that reaches it is cut at
 // the stage top instead of running through the title. The heading-band probe draws without the guard, so the intrusion is
 // still measured and reported (a soft finding the reviewers judge from the real frames).
 let lastHeading=null,lastBackdrop={},bandGuard=true;const CAPTION_GUARD=560;
 function guardHeadingBand(){
  if(!bandGuard||!lastHeading)return;
  const n=labels.length;
  ctx.save();ctx.setTransform(1,0,0,1,0,0);ctx.globalAlpha=1;ctx.shadowBlur=0;ctx.beginPath();ctx.rect(0,0,W,REGION.stage[1]-4);
  ctx.rect(0,CAPTION_GUARD,W,H-CAPTION_GUARD);ctx.clip();   // and the subtitle band, before the subtitles are drawn
  backdrop(ctx,lastBackdrop);heading(ctx,...lastHeading);ctx.restore();
  labels.length=n;
 }
 function backdrop(c,opts={}){lastBackdrop=opts||{};if(plainBackdrop){c.save();c.setTransform(1,0,0,1,0,0);c.globalAlpha=1;c.fillStyle=standard.palette.paper;c.fillRect(0,0,W,H);c.restore();return;}inkOff++;try{backdropDraw(c,opts);}finally{inkOff--;}}
 function backdropDraw(c,opts={}){const o={gradient:true,grain:true,vignette:true,...(opts||{})},p=standard.palette,dark=standard.theme==="dark";
  c.save();c.setTransform(1,0,0,1,0,0);c.globalAlpha=1;c.globalCompositeOperation="source-over";
  if(o.gradient){const g=c.createRadialGradient(640,300,40,640,330,900);g.addColorStop(0,p.paper);g.addColorStop(1,p.paper_deep||p.paper);c.fillStyle=g;c.fillRect(0,0,W,H);}
  if(o.grain){if(!grainCanvas){grainCanvas=document.createElement("canvas");grainCanvas.width=grainCanvas.height=256;const x=grainCanvas.getContext("2d"),im=x.createImageData(256,256);let r=7;
    for(let i=0;i<im.data.length;i+=4){r=(r*16807)%2147483647;const v=r%255;im.data[i]=im.data[i+1]=im.data[i+2]=v;im.data[i+3]=255;}x.putImageData(im,0,0);}
   c.globalAlpha=dark?.045:.035;c.globalCompositeOperation="overlay";for(let x=0;x<W;x+=256)for(let y=0;y<H;y+=256)c.drawImage(grainCanvas,x,y);c.globalAlpha=1;c.globalCompositeOperation="source-over";}
  if(o.vignette){const g=c.createRadialGradient(640,360,260,640,360,820);g.addColorStop(0,"rgba(0,0,0,0)");g.addColorStop(1,dark?"rgba(0,0,0,0.5)":"rgba(70,50,20,0.10)");c.fillStyle=g;c.fillRect(0,0,W,H);}
  c.restore();}
 // A.readout(ctx, label, value, x, y, color, align): an instrument reading — small label above, monospaced value below.
 function readout(c,label,value,x,y,color=null,align="left"){const p=standard.palette,ty=standard.type;
  c.save();c.letterSpacing="2px";text(c,label,x,y,ty.readout_label||14,p.muted,align,"sans");const lr=label?labels[labels.length-1]:null;if(lr)lr.role="readout_label";const mv=(lr&&lr.fitted&&lr.fitted.shift)||[0,0];c.restore();
  text(c,String(value),x+mv[0],y+mv[1]+(ty.readout||28)*1.2,ty.readout||28,color||p.ink,align,"mono");if(labels.length)labels[labels.length-1].role="readout";}
 // ---- Label layout engine ----------------------------------------------------
 // A.label places a label next to the thing it names, in the first free spot:
 // no drawn edges under it, no other label, inside its region and below the title
 // band. Call it after drawing the graphics it must avoid. It prefers the side you
 // ask for and only moves away when that side is blocked, so labels stay put.
 let headingDrawn=false,checks=[];
 const SIDE_ORDER={right:["right","above-right","below-right","above","below","left","above-left","below-left"],
  left:["left","above-left","below-left","above","below","right","above-right","below-right"],
  above:["above","above-right","above-left","right","left","below","below-right","below-left"],
  below:["below","below-right","below-left","right","left","above","above-right","above-left"]};
 const GAPS=[10,26,48,78,116];
 function deviceBox(c,x0,y0,x1,y1){const tr=c.getTransform();const pts=[[x0,y0],[x1,y0],[x0,y1],[x1,y1]].map(([px,py])=>new DOMPoint(px,py).matrixTransform(tr));
  return [Math.min(...pts.map(p=>p.x)),Math.min(...pts.map(p=>p.y)),Math.max(...pts.map(p=>p.x)),Math.max(...pts.map(p=>p.y))];}
 function sceneArea(){const s=standard.composition.scene_bounds;return [s[0],headingDrawn?Math.max(s[1],132):s[1],s[2],s[3]];}
 function inBox(b,x,y){return x>=b[0]&&x<=b[2]&&y>=b[1]&&y<=b[3];}
 // Fraction of pixels in a device box that sit on a drawn edge (lines, outlines), ignoring existing labels.
 function busyness(c,b){
  const X0=Math.max(0,Math.floor(b[0])),Y0=Math.max(0,Math.floor(b[1])),X1=Math.min(W,Math.ceil(b[2])),Y1=Math.min(H,Math.ceil(b[3])),w=X1-X0,h=Y1-Y0;
  if(w<3||h<3)return 1;
  const d=c.getImageData(X0,Y0,w,h).data,L=i=>.299*d[i]+.587*d[i+1]+.114*d[i+2];
  const others=labels.filter(l=>l.role!=="caption"&&l.bounds).map(l=>l.bounds);let edges=0,n=0;
  for(let y=0;y<h-1;y++)for(let x=0;x<w-1;x++){const gx=X0+x,gy=Y0+y;if(others.some(o=>inBox(o,gx,gy)))continue;n++;
   const i=(y*w+x)*4;if(Math.abs(L(i)-L(i+4))>36||Math.abs(L(i)-L(i+w*4))>36)edges++;}
  return n?edges/n:0;}
 function overlapsLabel(b){return labels.some(l=>l.role!=="caption"&&l.bounds&&Math.min(b[2],l.bounds[2])-Math.max(b[0],l.bounds[0])>1&&Math.min(b[3],l.bounds[3])-Math.max(b[1],l.bounds[1])>1);}
 // A.label(ctx, text, anchorX, anchorY, {size, color, family, side, within, leader, pad})
 function label(c,value,ax,ay,opts={}){
  if(!value)return null;
  if(!Number.isFinite(ax)||!Number.isFinite(ay))throw new Error(`A.label("${value}") got a position that is not a number (${ax}, ${ay}): check the variables; points returned by components are [x, y] arrays (p[0], p[1]), also readable as p.x / p.y`);
  const o={size:22,color:null,family:"sans",side:"right",within:null,leader:true,pad:4,...(opts||{})};
  const size=Math.max(o.size,standard.type.note_min||18),color=palColor(o.color,standard.palette.ink);
  c.save();c.font=(o.family==="eyebrow"?"600 ":o.family==="mono"?"300 ":"")+`${size}px ${FONTS[o.family]||FONTS.sans}`;
  const m=c.measureText(String(value)),tw=m.width,th=size*1.15;c.restore();
  const area=o.within?deviceBox(c,o.within[0],o.within[1],o.within[2],o.within[3]):sceneArea();
  const order=SIDE_ORDER[o.side]||SIDE_ORDER.right;let best=null;
  const skipBusy=o.pill===true||measuringStageFit||regionScan||suppressText;
  const gapsToTry=skipBusy?GAPS.slice(0,2):GAPS.slice(0,3);
  for(const g of gapsToTry){for(const side of order){
   const dx=side.includes("right")?g+tw/2:side.includes("left")?-(g+tw/2):0;
   const dy=side.startsWith("above")?-(g+th/2):side.startsWith("below")?g+th/2:0;
   const cx=ax+dx,cy=ay+dy,ub=[cx-tw/2-o.pad,cy-th/2-o.pad,cx+tw/2+o.pad,cy+th/2+o.pad],db=deviceBox(c,...ub);
   const outside=Math.max(0,area[0]-db[0])+Math.max(0,db[2]-area[2])+Math.max(0,area[1]-db[1])+Math.max(0,db[3]-area[3]);
   const clash=overlapsLabel(db);const busy=skipBusy?0:busyness(c,db);
   const score=outside*10+(clash?1000:0)+busy*400+g*.05;
   if(!best||score<best.score)best={score,cx,cy,g,db,clear:!outside&&!clash&&busy<.006};
   if(best.clear)break;}
   if(best&&best.clear)break;}
  const placed=best;
  if(o.leader&&placed.g>GAPS[1]){
   // Short leader from the anchor to the nearest point of the label box.
   const bx=Math.max(placed.cx-tw/2,Math.min(ax,placed.cx+tw/2)),by=Math.max(placed.cy-th/2,Math.min(ay,placed.cy+th/2));
   line(c,ax,ay,bx,by,standard.palette.hair||standard.palette.muted,1.2,0.85);}
  const usePill=o.pill===true||(o.pill!==false&&!placed.clear);
  if(usePill){
   const dark=standard.theme==="dark";
   const pw=tw+14,ph=Math.max(th+4,size+8);
   c.save();
   inkOff++;
   try{
    rr(c,placed.cx-pw/2,placed.cy-ph/2,pw,ph,7);
    c.fillStyle=suppressText?standard.palette.paper:(dark?"rgba(12,18,30,0.88)":"rgba(255,253,249,0.92)");
    c.fill();
    if(!suppressText){c.strokeStyle=tint(color,0.42);c.lineWidth=1;c.stroke();}
   }finally{inkOff--;}
   noAvoid=true;
   try{
    text(c,String(value),placed.cx,placed.cy,size,color,"center",o.family,o.weight??500);
    const rec=labels[labels.length-1];
    if(rec){rec.role="scene3d_pill";rec.placed={clear:true,gap:placed.g,pill:true};}
   }finally{noAvoid=false;}
   c.restore();
  }else{
   text(c,String(value),placed.cx,placed.cy,size,color,"center",o.family,o.weight??null);
   const rec=labels[labels.length-1];if(rec){rec.role=rec.role||"label";rec.placed={clear:placed.clear,gap:placed.g};}
  }
  return {x:placed.cx,y:placed.cy,width:tw,height:th,clear:usePill||placed.clear,moved:placed.g>GAPS[0],pill:usePill};
 }
 // A.within(ctx, name, [x0,y0,x1,y1] item, [x0,y0,x1,y1] container): assert the item sits inside the container now.
 function within(c,name,item,container){checks.push({kind:"within",name:String(name),item:deviceBox(c,...item),container:deviceBox(c,...container)});}

 // Heading-band probe: with text suppressed, any drawn edge in the title band is a graphic intruding on the title.
 function headingBand(){
  if(!headingDrawn)return null;
  const x0=64,y0=40,w=1216-64,h=124-40,d=ctx.getImageData(x0,y0,w,h).data,L=i=>.299*d[i]+.587*d[i+1]+.114*d[i+2];
  let edges=0,minX=W,maxX=0;
  for(let y=0;y<h-1;y++)for(let x=0;x<w-1;x++){const i=(y*w+x)*4;if(Math.abs(L(i)-L(i+4))>36||Math.abs(L(i)-L(i+w*4))>36){edges++;minX=Math.min(minX,x0+x);maxX=Math.max(maxX,x0+x);}}
  return {edges,span:edges?[minX,maxX]:null};
 }
 // Subtitle-band probe (11-05 smoke: matrix cells ran under the subtitle band and were cut by its fade): with text and
 // subtitles off, drawn edges below the stage (y 560–700) are a figure intruding on the subtitles.
 function captionBand(){
  const x0=64,y0=560,w=1216-64,h=700-560,d=ctx.getImageData(x0,y0,w,h).data,L=i=>.299*d[i]+.587*d[i+1]+.114*d[i+2];
  let edges=0,minX=W,maxX=0,minY=H;
  for(let y=0;y<h-1;y++)for(let x=0;x<w-1;x++){const i=(y*w+x)*4;if(Math.abs(L(i)-L(i+4))>36||Math.abs(L(i)-L(i+w*4))>36){edges++;minX=Math.min(minX,x0+x);maxX=Math.max(maxX,x0+x);minY=Math.min(minY,y0+y);}}
  return {edges,span:edges?[minX,maxX]:null,top:edges?minY:null};
 }
 function sceneBands(t, record=false){
  suppressText=true;bandGuard=false;
  try{
   if(record){
    tracking=true;
    return drawAt(t,false,true).scene;
   }
   drawAt(t,false);
   return {heading:headingBand(),caption:captionBand()};
  }finally{tracking=false;suppressText=false;bandGuard=true;}
 }
 const TAU=Math.PI*2;
 // ---- Ink tracking ----------------------------------------------------------
 // While a frame is measured, every stroke/fill the scene draws (not the backdrop,
 // not text, not the subtitle band) is recorded as a device-space box. A.subject and
 // the orphan-symbol check compare declarations and labels with what was really drawn.
 let ink=[],inkOff=0,tracking=false,pathBox=null,captionText=false;
 let stageFit=null,measuringStageFit=false,stageMeasureBoxes=[],stageMeasureSkip=0,stageUsedCamera=false;
 // NaN geometry draws nothing; it must not poison the checks (v4 audit T4).
 // Bounding boxes are measured in output pixels, after Canvas transforms.
 let regionScan = false, activeGraphic = null, frameRegions = null;
 let frameInk = null, frameOverflow = null;
 let connectorDepth = 0;
 let layoutProbe = false, layoutFrames = [];
 let movableOptions = new Map(), layoutOffsets = new Map();
 // A connector can span several layout zones. Keep its ink in the
 // obstruction checks while measuring the connected item's own bounds.
 function connector(draw) {
  connectorDepth++;
  try { return draw(); }
  finally { connectorDepth--; }
 }
 function extendBounds(a,b) {
  return a ? [Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[2],b[2]),Math.max(a[3],b[3])] : b.slice();
 }
 function graphic(c,name,draw,options={}) {
  if(typeof name!=="string" || !name.trim() || typeof draw!=="function")
   throw new Error("A.graphic(ctx, name, () => { draw the related shapes })");
  if(!regionScan || suppressText) return draw();
  if(activeGraphic) throw new Error("A.graphic groups must not be nested");
  const group = {name, box:null, separate:options.separate === true, parent:options.parent};
  const firstLabel = labels.length;
  activeGraphic=group;
  try { return draw(); }
  finally {
   activeGraphic=null;
   if (group.separate) {
   group.layoutBox = labels.slice(firstLabel).reduce((box, label) => {
    label.layoutOwner = name;
    return label.alpha >= .15 && label.bounds ? extendBounds(box, label.bounds) : box;
   }, group.box);
   }
   if (group.box || group.layoutBox) frameRegions.push(group);
  }
 }
 function movable(c, name, draw, {axis="both", maxShift=48}={}) {
  if (!["both","x","y"].includes(axis) || !Number.isFinite(maxShift) || maxShift < 0 || maxShift > 120) {
   throw Error("A.movable needs axis both, x or y and a maxShift of 0–120 pixels");
  }
  if (layoutProbe) movableOptions.set(name, {axis,maxShift});
  const offset = layoutOffsets.get(name);
  if (!offset) return graphic(c,name,draw,{separate:true});
  c.save();
  try {
   const transform = c.getTransform();
   const sfScale = stageFit && stageFit.applied ? stageFit.scale : 1;
   transform.e += offset[0] * sfScale;
   transform.f += offset[1] * sfScale;
   c.setTransform(transform);
   return graphic(c,name,draw,{separate:true});
  } finally { c.restore(); }
 }
 function measureLayoutFrames(start,end,fps) {
  layoutProbe = regionScan = tracking = true;
  try {
   for (let frame=start; frame<end; frame++) {
    drawAt(frame/fps);
    const boxes = frameRegions.filter(row=>row.layoutBox);
    if (!boxes.some(row=>movableOptions.has(row.name))) continue;
    layoutFrames.push({
     boxes,
     obstacles: [
      ...frameInk.filter(row=>!movableOptions.has(row.owner)),
      ...labels.filter(row=>row.alpha>=.15 && !movableOptions.has(row.layoutOwner))
       .map(row=>({box:row.bounds})),
     ],
    });
   }
  } finally {
   layoutProbe = regionScan = tracking = false;
   frameRegions = frameInk = frameOverflow = null;
  }
 }
 function resolveMovableLayout() {
  const margins = standard.composition.scene_bounds;
  const stage = [margins[0],Math.max(132,margins[1]),margins[2],margins[3]];
  const shifted = (box,x,y) => [box[0]+x,box[1]+y,box[2]+x,box[3]+y];
  for (const [name,{axis,maxShift}] of movableOptions) {
   const frames = layoutFrames.flatMap(({boxes,obstacles}) => {
    const described = boxes.filter(row=>row.name===name);
    if (described.length!==1) return [];
    const others = boxes.filter(row=>row.name!==name).map(row => {
     const [x,y] = layoutOffsets.get(row.name) || [0,0];
     return {box:shifted(row.layoutBox,x,y),gap:10};
    });
    const [own] = described;
    const near = obstacles.filter(row=>row.box && !separatedBoxes(own.layoutBox,row.box,maxShift+10));
    return [{box:own.layoutBox, obstacles:others.concat(near)}];
   });
   const move = Math.floor(maxShift/2);
   const steps = Array.from({length:move*2+1},(_,i)=>(i-move)*2);
   const candidates = [];
   for (const x of axis==="y"?[0]:steps) for (const y of axis==="x"?[0]:steps) {
    if (Math.hypot(x,y)<=maxShift) candidates.push([x,y]);
   }
   candidates.sort((a,b)=>Math.hypot(...a)-Math.hypot(...b) || Math.abs(a[0])-Math.abs(b[0]) || b[1]-a[1] || a[0]-b[0]);
   const clear = candidates.find(([x,y])=>frames.every(({box,obstacles})=>{
    const proposed = shifted(box,x,y);
    return containsBox(stage,proposed)
      && obstacles.every(row=>separatedBoxes(proposed,row.box,row.gap ?? 6));
   }));
   if (clear?.some(Boolean)) layoutOffsets.set(name,clear);
  }
  layoutFrames = [];
  return [...layoutOffsets].map(([name,[dx,dy]])=>({name,dx,dy}));
 }
 function containsBox(outer, inner, gap=0) {
  return inner[0] >= outer[0]+gap && inner[1] >= outer[1]+gap
    && inner[2] <= outer[2]-gap && inner[3] <= outer[3]-gap;
 }
 function separatedBoxes(a, b, gap) {
  return a[2]+gap <= b[0] || b[2]+gap <= a[0] || a[3]+gap <= b[1] || b[3]+gap <= a[1];
 }
 function isLayoutBox(box) {
  return Array.isArray(box) && box.length === 4 && box.every(Number.isFinite)
    && box[0] < box[2] && box[1] < box[3];
 }
 // Place a box of fixed size nearest its requested position. Obstacles can
 // reserve the complete swept area of a moving object.
 function placeBox(preferred, area, obstacles=[], {gap=10}={}) {
  if (!isLayoutBox(preferred) || !isLayoutBox(area) || !Array.isArray(obstacles)
      || obstacles.length > 32 || !obstacles.every(isLayoutBox) || !Number.isFinite(gap) || gap < 0) {
   throw Error("A.placeBox needs finite [left, top, right, bottom] boxes, at most 32 obstacles and a nonnegative gap");
  }
  const [left, top, right, bottom] = area;
  const width = preferred[2]-preferred[0], height = preferred[3]-preferred[1];
  if (width > right-left || height > bottom-top) return null;
  const x = clamp(preferred[0], left, right-width), y = clamp(preferred[1], top, bottom-height);
  const xs = [x], ys = [y];
  for (const [x0,y0,x1,y1] of obstacles) {
   xs.push(x0-gap-width, x1+gap);
   ys.push(y0-gap-height, y1+gap);
  }
  let best = null, distance = Infinity;
  for (const startX of xs) for (const startY of ys) {
   const candidate = [startX,startY,startX+width,startY+height];
   const cost = (startX-preferred[0])**2 + (startY-preferred[1])**2;
   if (cost >= distance || !containsBox(area,candidate)
       || obstacles.some(box => !separatedBoxes(candidate,box,gap))) continue;
   best = candidate;
   distance = cost;
  }
  return best;
 }
 function boxArea(box) {
  return Math.max(0, box[2] - box[0]) * Math.max(0, box[3] - box[1]);
 }
 function isImplicitContainer(outerRow, innerRow, gap=10) {
  if (!outerRow.isContainer) return false;
  if (outerRow.parent !== undefined || innerRow.parent !== undefined) return false;
  if (movableOptions.has(outerRow.name) || movableOptions.has(innerRow.name)) return false;
  const outer = outerRow.layoutBox, inner = innerRow.layoutBox;
  const innerArea = boxArea(inner);
  if (!(innerArea > 0)) return false;
  if (containsBox(outer, inner, gap) && boxArea(outer) >= 2.2 * innerArea) return true;
  if (outerRow.rings) {
   const corners = [[inner[0],inner[1]],[inner[2],inner[1]],[inner[0],inner[3]],[inner[2],inner[3]]];
   for (const [rcx, rcy, rr] of outerRow.rings) {
    if (rr > gap && Math.PI * rr * rr >= 2.2 * innerArea
        && corners.every(([px, py]) => Math.hypot(px - rcx, py - rcy) <= rr - gap)) {
     return true;
    }
   }
  }
  return false;
 }
 function protectedBoxIssues(t) {
  const issues = [];
  const boxes = frameRegions.filter(row => row.layoutBox);
  const byName = new Map();
  const safe = standard.composition.scene_bounds;
  const stage = [safe[0], Math.max(132,safe[1]), safe[2], safe[3]];
  const gap = 10;
  function report(reason, a, b, evidence) {
   const members = b ? [a,b] : [a];
   issues.push({kind:"scene_region_box_violation", seconds:t, elements:members.map(row => row.name),
    bounds:members.map(row => row.layoutBox), collision_key:[reason,...members.map(row => row.name)], evidence});
  }
  for (const row of boxes) {
   if (byName.has(row.name)) report("duplicate",row,null,`Use a distinct name for box “${row.name}”.`);
   byName.set(row.name,row);
  }
  for (const [i,row] of boxes.entries()) {
   const parent = byName.get(row.parent);
   if (row.parent !== undefined) {
    if (!parent || parent === row || parent.parent !== undefined || !containsBox(parent.layoutBox,row.layoutBox,gap)) {
     report("containment",row,parent,`Keep “${row.name}” inside its visible parent “${row.parent}” with ${gap}px of padding at ${t.toFixed(3)}s.`);
    }
   } else if (!containsBox(stage,row.layoutBox)) {
    report("stage",row,null,`Keep box “${row.name}” within the stage at ${t.toFixed(3)}s.`);
   }
   for (const other of boxes.slice(i+1)) {
    if (row.parent === other.name || other.parent === row.name) continue;
    if (isImplicitContainer(row, other, gap) || isImplicitContainer(other, row, gap)) continue;
    if (!separatedBoxes(row.layoutBox,other.layoutBox,gap)) {
     report("spacing",row,other,`Give boxes “${row.name}” and “${other.name}” ${gap}px of clearance at ${t.toFixed(3)}s.`);
    }
   }
  }
  return issues;
 }
 function regionConflicts(t) {
  const issues = protectedBoxIssues(t);
  if (frameOverflow) {
   const {name, box} = frameOverflow;
   issues.push({kind:"scene_region_box_violation", seconds:t, elements:[name],
    bounds:[box], collision_key:["canvas_overflow", name],
    evidence:`“${name}” extends outside the canvas at ${t.toFixed(3)}s (bounding box: ${box.map(Math.round).join(", ")}). Fit the geometry and its stroke into the drawing area. For data marks, map the full data domain to the available pixel span.`});
  }
  const visible = labels.flatMap((label, index) => label.alpha >= .3 && label.bounds && String(label.text ?? "").trim()
    ? [{...label, index, name:String(label.text).slice(0, 60), box:label.bounds}] : []);
  const glyphProbes = [];
  for (const [i, a] of visible.entries()) {
   for (const b of visible.slice(i + 1)) {
    if (a.alpha < .97 && b.alpha < .97 && a.alpha + b.alpha <= 1.15) continue;
    const [w, h] = regionIntersection(a.box, b.box);
    const smallerArea = Math.min(...[a,b].map(row => (row.box[2]-row.box[0])*(row.box[3]-row.box[1])));
    if (w < 3 || h < 3 || w*h < .12*smallerArea) continue;
    issues.push({kind:"scene_region_text_collision", seconds:t, elements:[a.name,b.name],
     bounds:[a.box,b.box], overlap_px:[w,h], collision_key:[a.index,b.index],
     evidence:`“${a.name}” and “${b.name}” overlap at ${t.toFixed(3)}s. Give the two visible labels separate space.`});
   }
   if (a.role !== "card" && a.role !== "caption" && !a.isHeading) {
    const aArea = Math.max(1, (a.box[2]-a.box[0])*(a.box[3]-a.box[1]));
    for (const cb of cardBoxes) {
     if (cb.alpha < .3) continue;
     const [cw, ch] = regionIntersection(a.box, cb.box);
     if (cw < 4 || ch < 4 || cw*ch < .20*aArea) continue;
     issues.push({kind:"scene_region_text_on_card", seconds:t, elements:[a.name, cb.title],
      bounds:[a.box, cb.box], overlap_px:[cw, ch], collision_key:["card_text", a.index, cb.id],
      evidence:`文字/公式“${a.name}”叠画在封闭卡片“${cb.title}”内部！请改用 A.container(ctx,x,y,w,h,{label}) 放公式/子内容，或把多行文案放进 A.card(..., { lines:[...] })，绝不在 A.card 内部手画文字/公式。`});
     break;
    }
   }
   const [x0,y0,x1,y1] = a.box;
   // Ignore grazing edges. Inspect pixels inside the label instead of treating a
   // graphic group's enclosing rectangle (including its empty interior) as ink.
   const innerX = Math.min(4,(x1-x0)*.12);
   const innerY = Math.min(3,(y1-y0)*.15);
   const x = Math.max(0,Math.ceil(x0+innerX)), y = Math.max(0,Math.ceil(y0+innerY));
   const w = Math.min(W,Math.floor(x1-innerX))-x, h = Math.min(H,Math.floor(y1-innerY))-y;
   if (w < 4 || h < 4) continue;
   // Check each primitive's rectangle so the empty space between chart
   // marks does not trigger an expensive pixel read or a second render.
   const right = x+w, bottom = y+h;
   if (!frameInk.some(({box:b}) => b[0]<right && b[2]>x && b[1]<bottom && b[3]>y)) continue;
   glyphProbes.push({label:a,x,y,w,h,withText:ctx.getImageData(x,y,w,h).data});
  }
  for (let i = 0; i < cardBoxes.length; i++) {
   const ca = cardBoxes[i];
   if (ca.alpha < .3) continue;
   for (let j = i + 1; j < cardBoxes.length; j++) {
    const cb = cardBoxes[j];
    if (cb.alpha < .3) continue;
    const [cw, ch] = regionIntersection(ca.box, cb.box);
    const smaller = Math.max(1, Math.min((ca.box[2]-ca.box[0])*(ca.box[3]-ca.box[1]), (cb.box[2]-cb.box[0])*(cb.box[3]-cb.box[1])));
    if (cw < 4 || ch < 4 || (cw*ch < .04*smaller && !(cw >= 24 && ch >= 8) && !(ch >= 24 && cw >= 8))) continue;
    issues.push({kind:"scene_region_card_overlap", seconds:t, elements:[ca.title, cb.title],
     bounds:[ca.box, cb.box], overlap_px:[cw, ch], collision_key:["card_card", ca.id, cb.id],
     evidence:`卡片“${ca.title}”[${ca.box.map(Math.round).join(",")}]与卡片“${cb.title}”[${cb.box.map(Math.round).join(",")}]重叠(${Math.round(cw)}×${Math.round(ch)}px)！请增大竖向/横向间距或缩小卡片高度；若需外框包内卡，外框必须用 A.container。`});
   }
  }
  for (let i = 0; i < containerBoxes.length; i++) {
   const co = containerBoxes[i];
   if (co.alpha < .3) continue;
   for (let j = i + 1; j < containerBoxes.length; j++) {
    const c2 = containerBoxes[j];
    if (c2.alpha < .3) continue;
    if (containsBox(co.box, c2.box, -4) || containsBox(c2.box, co.box, -4)) continue;
    const [cw, ch] = regionIntersection(co.box, c2.box);
    if (cw < 8 || ch < 8) continue;
    issues.push({kind:"scene_region_container_overlap", seconds:t, elements:[co.title, c2.title],
     bounds:[co.box, c2.box], overlap_px:[cw, ch], collision_key:["cont_cont", co.id, c2.id],
     evidence:`容器“${co.title}”[${co.box.map(Math.round).join(",")}]与容器“${c2.title}”[${c2.box.map(Math.round).join(",")}]互相重叠(${Math.round(cw)}×${Math.round(ch)}px)！请错开两容器坐标。`});
   }
   for (const cb of cardBoxes) {
    if (cb.alpha < .3) continue;
    if (co.headerBox) {
     const [hw, hh] = regionIntersection(cb.box, co.headerBox);
     if (hw >= 6 && hh >= 6) {
      issues.push({kind:"scene_region_container_header_overlap", seconds:t, elements:[cb.title, co.title],
       bounds:[cb.box, co.headerBox], overlap_px:[hw, hh], collision_key:["cont_hdr_card", co.id, cb.id],
       evidence:`卡片“${cb.title}”[${cb.box.map(Math.round).join(",")}]压住了容器“${co.title}”顶部标题栏[${co.headerBox.map(Math.round).join(",")}]！框内卡片 y 必须 >= ${Math.round(co.box[1]+48)}。`});
     }
    }
    const cx = (cb.box[0] + cb.box[2]) / 2, cy = (cb.box[1] + cb.box[3]) / 2;
    if (inBox(co.box, cx, cy)) {
     const over = Math.max(co.box[0]-cb.box[0], co.box[1]-cb.box[1], cb.box[2]-co.box[2], cb.box[3]-co.box[3]);
     if (over > 8) {
      issues.push({kind:"scene_region_card_overflow_container", seconds:t, elements:[cb.title, co.title],
       bounds:[cb.box, co.box], collision_key:["cont_overflow", co.id, cb.id],
       evidence:`子卡片“${cb.title}”[${cb.box.map(Math.round).join(",")}]冲出了外层容器“${co.title}”[${co.box.map(Math.round).join(",")}]边界 ${Math.round(over)}px！请加大容器尺寸或缩小子卡片。`});
     }
    }
   }
  }
  if (!glyphProbes.length) return issues;
  suppressText = true;
  try {
   drawAt(t);
   for (const {label,x,y,w,h,withText} of glyphProbes) {
    const under = ctx.getImageData(x,y,w,h).data;
    const edge = (i,j) => Math.max(Math.abs(under[i]-under[j]),
     Math.abs(under[i+1]-under[j+1]), Math.abs(under[i+2]-under[j+2])) >= 42;
    const columns = new Set(), rows = new Set();
    let edges = 0, glyphPixels = 0;
    for (let py=0; py<h; py++) for (let px=0; px<w; px++) {
     const i = (py*w+px)*4;
     if (Math.max(Math.abs(withText[i]-under[i]), Math.abs(withText[i+1]-under[i+1]),
      Math.abs(withText[i+2]-under[i+2])) >= 32) glyphPixels++;
     if ((px+1<w && edge(i,i+4)) || (py+1<h && edge(i,i+w*4))) {
      edges++;
      columns.add(px);
      rows.add(py);
     }
    }
    const crossesText = edges >= 12 && (columns.size >= Math.max(8,w*.22) || rows.size >= Math.max(6,h*.55));
    const hidesText = label.alpha >= .75 && glyphPixels < Math.max(4,w*h*.012);
    if (!crossesText && !hidesText) continue;
    issues.push({kind:"scene_region_text_obstruction",seconds:t,elements:[label.name],
     bounds:[label.box], collision_key:[label.index], edge_pixels:edges, visible_text_pixels:glyphPixels,
     evidence:`A drawing crosses or obscures “${label.name}” at ${t.toFixed(3)}s. Move the label or its crossing stroke.`});
   }
  } finally {
   suppressText = false;
  }
  return issues;
 }
 function regionIntersection(a, b) {
  return [Math.min(a[2],b[2])-Math.max(a[0],b[0]), Math.min(a[3],b[3])-Math.max(a[1],b[1])];
 }
 function inkAdd(b,alpha){if(!tracking||inkOff>0||!b||!b.every(Number.isFinite))return;const w=b[2]-b[0],h=b[3]-b[1];if(w<=0&&h<=0)return;
  if(regionScan&&!suppressText&&alpha>=.15&&w>0&&h>0){
   if(activeGraphic && !connectorDepth)activeGraphic.box=extendBounds(activeGraphic.box,b);
   frameInk.push({box:b,owner:activeGraphic?.name});
   // Allow a small overscan for strokes and effects. A plane or other
   // explicit Canvas clip can legitimately contain off-canvas geometry.
   const overscan = 24;
   if(!clipActive && !frameOverflow
      && (b[0]<-overscan || b[1]<-overscan || b[2]>W+overscan || b[3]>H+overscan)){
    frameOverflow={name:activeGraphic?.name ?? "ungrouped drawing",box:b};
   }
  }
  if(alpha<.15)return;
  if(w*h>=W*H*.85)return;
  if(measuringStageFit&&!clipActive&&stageMeasureSkip<=0)stageMeasureBoxes.push([b[0],b[1],b[2],b[3]]);
  const box=[Math.max(0,b[0]),Math.max(0,b[1]),Math.min(W,b[2]),Math.min(H,b[3])];ink.push(box);if(!suppressText&&w*h<W*H*.35&&frameRawBoxes.length<400)frameRawBoxes.push(box);if(scene)sceneRaw(box);}
 // ---- 图元记录（P1）：关键帧上把每一次 fillRect / path / arc 的几何记下来，供离线体检与"数↔形"校验。
 // 只在 record 帧开启（每镜 3–6 帧），不拖慢普通渲染。raw ctx 画的柱、扇区、线因此第一次变成可读的数据。
 let prims=null,primArcs=null,primFull=false;
 function primPush(row){
   if(!prims||primFull)return;
   if(prims.length>=800){primFull=true;prims.push({truncated:true});return;}
   prims.push(row);
 }
 function primLine(){try{const f=agentFrames();return f.length?f[0].line:null;}catch(e){return null;}}
 let clipActive=false;
 function instrument(c){
  if(c.__inked)return;c.__inked=true;
  const P=(x,y)=>{if(!tracking||inkOff>0||!Number.isFinite(x)||!Number.isFinite(y))return;const p=new DOMPoint(x,y).matrixTransform(c.getTransform());
   if(!pathBox)pathBox=[p.x,p.y,p.x,p.y];else{pathBox[0]=Math.min(pathBox[0],p.x);pathBox[1]=Math.min(pathBox[1],p.y);pathBox[2]=Math.max(pathBox[2],p.x);pathBox[3]=Math.max(pathBox[3],p.y);}};
  const wrap=(name,fn)=>{const orig=c[name].bind(c);c[name]=function(...a){fn(...a);return orig(...a);};};
  // The canvas API cannot report its current clip. A clipped arc is left
  // unmeasured because its centerline may only be partly visible.
  const clips=[];
  wrap("save",()=>clips.push(clipActive));
  wrap("restore",()=>{if(clips.length)clipActive=clips.pop();});
  wrap("clip",()=>{clipActive=true;});
  wrap("beginPath",()=>{pathBox=null;primArcs=null;});
  wrap("moveTo",(x,y)=>P(x,y));wrap("lineTo",(x,y)=>P(x,y));
  wrap("quadraticCurveTo",(a,b,x,y)=>{P(a,b);P(x,y);});
  wrap("bezierCurveTo",(a,b,d,e,x,y)=>{P(a,b);P(d,e);P(x,y);});
  function ellipseBounds(x,y,rx,ry,rotation,start,end,ccw) {
   if(!regionScan&&!measuringStageFit){const r=Math.max(rx,ry);P(x-r,y-r);P(x+r,y+r);return;}
   const tr=c.getTransform(),co=Math.cos(rotation),si=Math.sin(rotation);
   const angleX=Math.atan2(ry*(-tr.a*si+tr.c*co),rx*(tr.a*co+tr.c*si));
   const angleY=Math.atan2(ry*(-tr.b*si+tr.d*co),rx*(tr.b*co+tr.d*si));
   const mod=a=>((a%(2*Math.PI))+2*Math.PI)%(2*Math.PI);
   const direction=ccw?-1:1,delta=(end-start)*direction;
   const sweep=delta>=2*Math.PI?2*Math.PI:mod(delta);
   for(const a of [start,end,angleX,angleX+Math.PI,angleY,angleY+Math.PI]){
    if(a!==start&&a!==end&&mod(direction*(a-start))>sweep+1e-10)continue;
    const u=rx*Math.cos(a),v=ry*Math.sin(a);
    P(x+u*co-v*si,y+u*si+v*co);
   }
  }
  wrap("arc",(x,y,r,a0,a1,ccw)=>{ellipseBounds(x,y,r,r,0,a0,a1,ccw);
   if(prims){const t=c.getTransform();(primArcs=primArcs||[]).push({cx:x,cy:y,r:r,scale:Math.hypot(t.a,t.b),a0:a0??0,a1:a1??Math.PI*2});}});
  wrap("arcTo",(a,b,x,y)=>{P(a,b);P(x,y);});
  wrap("ellipse",ellipseBounds);
  const pathRect=(x,y,w,h)=>{P(x,y);P(x+w,y);P(x,y+h);P(x+w,y+h);};
  wrap("rect",pathRect);
  if(c.roundRect)wrap("roundRect",pathRect);
  for(const name of ["createRadialGradient","createLinearGradient","createConicGradient"]){
   if(!c[name])continue;const orig=c[name].bind(c);
   c[name]=function(...a){if(!a.every(Number.isFinite))throw new Error(`${name}(${a.map(v=>String(v)).join(", ")}): a position or radius is undefined or NaN (v4 audit: the usual cause is a field that does not exist, e.g. L.side, or 0/0) — check the variables on this line`);
    if(name==="createRadialGradient"&&(a[2]<0||a[5]<0))throw new Error(`createRadialGradient: radius ${a[2]<0?a[2]:a[5]} is negative — use Math.max(0, r)`);return orig(...a);};}
  const strokeBounds=b=>{
   const t=c.getTransform(),half=c.lineWidth/2;
   const x=(regionScan?Math.hypot(t.a,t.c):Math.hypot(t.a,t.b))*half;
   const y=regionScan?Math.hypot(t.b,t.d)*half:x;
   return [b[0]-x,b[1]-y,b[2]+x,b[3]+y];
  };
  wrap("stroke",(path)=>{if(prims&&pathBox)primPush({op:"stroke",box:pathBox.slice(),color:String(c.strokeStyle),width:c.lineWidth,alpha:c.globalAlpha,arcs:primArcs||undefined,line:primLine()});
   if(path||!pathBox)return;inkAdd(strokeBounds(pathBox),c.globalAlpha);});
  wrap("fill",(path)=>{if(prims&&pathBox&&!(path&&typeof path!=="string"))primPush({op:"fill",box:pathBox.slice(),color:String(c.fillStyle),alpha:c.globalAlpha,arcs:primArcs||undefined,line:primLine()});
   if(path&&typeof path!=="string")return;if(pathBox)inkAdd(pathBox.slice(),c.globalAlpha);});
  const rectBox=(x,y,w,h)=>{const t=c.getTransform(),pts=[[x,y],[x+w,y],[x,y+h],[x+w,y+h]].map(([px,py])=>new DOMPoint(px,py).matrixTransform(t));
   return [Math.min(...pts.map(p=>p.x)),Math.min(...pts.map(p=>p.y)),Math.max(...pts.map(p=>p.x)),Math.max(...pts.map(p=>p.y))];};
  wrap("fillRect",(x,y,w,h)=>{if(prims)primPush({op:"rect",box:rectBox(x,y,w,h),fill:String(c.fillStyle),alpha:c.globalAlpha,line:primLine()});
   if(tracking&&!inkOff)inkAdd(rectBox(x,y,w,h),c.globalAlpha);});
  wrap("strokeRect",(x,y,w,h)=>{if(prims)primPush({op:"rect",box:rectBox(x,y,w,h),stroke:String(c.strokeStyle),width:c.lineWidth,alpha:c.globalAlpha,line:primLine()});
   if(tracking&&!inkOff){const b=rectBox(x,y,w,h);inkAdd(regionScan?strokeBounds(b):b,c.globalAlpha);}});
  wrap("drawImage",(...a)=>{if(!tracking||inkOff)return;const n=a.length;const [x,y,w,h]=n>=9?a.slice(5,9):n>=5?a.slice(1,5):[a[1],a[2],a[0].width,a[0].height];inkAdd(rectBox(x,y,w,h),c.globalAlpha);});
 }
 const quiet=(fn)=>{inkOff++;try{return fn();}finally{inkOff--;}};
 // A.subject(ctx, "name", [x0,y0,x1,y1]): declare the shot's main subject (one object or one group) at this moment.
 // The host measures how much of that box the drawing really fills; render_preview reports a subject that is too small.
 // A.subject(ctx, "name", () => { draw it }) measures exactly the ink that function draws (preferred).
 function subject(c,name,box){
  // A.subject("name", fn) without ctx (11-07 maths batch: 6 versions of one shot crashed with "box is not iterable").
  if(typeof c==="string"){box=name;name=c;c=ctx;}
  if(typeof box!=="function"&&!(Array.isArray(box)&&box.length===4))throw new Error('A.subject takes (ctx, "name", () => { draw it }) or (ctx, "name", [x0, y0, x1, y1])');
  if(typeof box==="function"){const n0=ink.length,out=box(),own=ink.slice(n0);let u=null;
   for(const b of own)u=u?[Math.min(u[0],b[0]),Math.min(u[1],b[1]),Math.max(u[2],b[2]),Math.max(u[3],b[3])]:b.slice();
   checks.push({kind:"subject",name:String(name),mode:"callback",own:u,t:currentT});return out;}
  checks.push({kind:"subject",name:String(name),mode:"box",declared:deviceBox(c,...box),t:currentT});}
 function measureSubjects(){
  const stage=[64,132,1216,544],sa=(stage[2]-stage[0])*(stage[3]-stage[1]);
  for(const k of checks){if(k.kind!=="subject")continue;if(k.mode==="callback"&&!k.own){k.drawn=null;k.stage_fraction=0;k.span=[0,0];k.fill=[0,0];continue;}
   const d=k.mode==="callback"?k.own:k.declared;let u=k.mode==="callback"?k.own.slice():null;
   for(const b of (k.mode==="callback"?[]:ink)){const x0=Math.max(b[0],d[0]),y0=Math.max(b[1],d[1]),x1=Math.min(b[2],d[2]),y1=Math.min(b[3],d[3]);if(x1<=x0||y1<=y0)continue;
    u=u?[Math.min(u[0],x0),Math.min(u[1],y0),Math.max(u[2],x1),Math.max(u[3],y1)]:[x0,y0,x1,y1];}
   const sx0=Math.max(stage[0],u?u[0]:0),sy0=Math.max(stage[1],u?u[1]:0),sx1=Math.min(stage[2],u?u[2]:0),sy1=Math.min(stage[3],u?u[3]:0);
   k.drawn=u?u.map(Math.round):null;k.declared=d.map(Math.round);
   k.stage_fraction=u&&sx1>sx0&&sy1>sy0?+(((sx1-sx0)*(sy1-sy0))/sa).toFixed(3):0;
   k.span=u?[+((sx1-sx0)/(stage[2]-stage[0])).toFixed(3),+((sy1-sy0)/(stage[3]-stage[1])).toFixed(3)]:[0,0];
   k.fill=u?[+((u[2]-u[0])/Math.max(1,d[2]-d[0])).toFixed(3),+((u[3]-u[1])/Math.max(1,d[3]-d[1])).toFixed(3)]:[0,0];}
 }
 // Short symbols ("?", "→", "×") that sit far from any drawing read as stray marks.
 function orphans(){const out=[];
  for(const l of labels){if(!l.bounds||(l.alpha??1)<.5||["caption","math","readout","readout_label","eyebrow"].includes(l.role))continue;
   const s=String(l.text||"").trim();if(!s||Array.from(s).length>2)continue;
   const b=l.bounds,m=36,near=ink.some(k=>k[0]<b[2]+m&&k[2]>b[0]-m&&k[1]<b[3]+m&&k[3]>b[1]-m);
   const buddy=labels.some(o=>o!==l&&o.bounds&&o.role!=="caption"&&Array.from(String(o.text||"")).length>2&&o.bounds[0]<b[2]+24&&o.bounds[2]>b[0]-24&&o.bounds[1]<b[3]+24&&o.bounds[3]>b[1]-24);
   // Colour-coded equations can draw model-bound numbers and typeset operators separately.
   const formulaMember=/^\d+$/.test(s)&&labels.some(o=>{
    if(o.role!=="math"||!o.bounds||(o.alpha??1)<.5||!/^[+\-−×÷=*/<>≤≥≈]$/.test(String(o.text).trim()))return false;
    const [left,top,right,bottom]=o.bounds;
    const gap=Math.max(left-b[2],b[0]-right);
    const overlap=Math.min(bottom,b[3])-Math.max(top,b[1]);
    return gap>=0&&gap<=24&&overlap>=Math.min(bottom-top,b[3]-b[1])/2;
   });
   if(!near&&!buddy&&!formulaMember)out.push({kind:"orphan",text:s,bounds:b.map(Math.round)});}
  return out;}
 let currentT=0;

 // ---- Colour helpers --------------------------------------------------------
 function rgb(color){const s=String(color||"").trim();
  if(s[0]==="#"){let h=s.slice(1);if(h.length<=4)h=h.split("").map(x=>x+x).join("");return [parseInt(h.slice(0,2),16),parseInt(h.slice(2,4),16),parseInt(h.slice(4,6),16),h.length>=8?parseInt(h.slice(6,8),16)/255:1];}
  const m=/rgba?\(([^)]+)\)/.exec(s);if(m){const v=m[1].split(/[ ,\/]+/).filter(Boolean).map(Number);return [v[0],v[1],v[2],v[3]??1];}
  return [128,128,128,1];}
 // A.tint(color, alpha): the same colour at a given opacity (fills, washes).
 function tint(color,alpha){const [r,g,b]=rgb(col(color));return `rgba(${r},${g},${b},${alpha})`;}
 // Colour names (A.C keys) or literal colours.
 function col(c){return palColor(c,standard.palette.ink);}
 function rr(c,x,y,w,h,r){r=Math.max(0,Math.min(r,w/2,h/2));c.beginPath();c.moveTo(x+r,y);c.lineTo(x+w-r,y);c.quadraticCurveTo(x+w,y,x+w,y+r);c.lineTo(x+w,y+h-r);c.quadraticCurveTo(x+w,y+h,x+w-r,y+h);c.lineTo(x+r,y+h);c.quadraticCurveTo(x,y+h,x,y+h-r);c.lineTo(x,y+r);c.quadraticCurveTo(x,y,x+r,y);c.closePath();}
 const boxOf=(x,y,w,h)=>({x,y,w,h,left:x,top:y,right:x+w,bottom:y+h,cx:x+w/2,cy:y+h/2,ports:{top:[x+w/2,y],bottom:[x+w/2,y+h],left:[x,y+h/2],right:[x+w,y+h/2]}});
 // Motion helpers: A.reveal(t, start, dur) eased 0..1; A.stagger(t, start, step, n, dur) one progress per item.
 const reveal=(t,start,dur=.6)=>ease((t-start)/Math.max(.001,dur));
 const stagger=(t,start,step,n,dur=.5)=>Array.from({length:Math.max(0,n|0)},(_,i)=>reveal(t,start+i*step,dur));

 // ---- Cards, containers, tokens ----------------------------------------------
 // Helper: clamp a local box's device-space bounds into sceneArea() via current transform inverse.
 function clampLocalBoxToScene(c,bx,by,bw,bh,clampY){
  const tr=c.getTransform();
  if(!Number.isFinite(tr.a)||Math.abs(tr.a*tr.d-tr.b*tr.c)<1e-6)return [bx,by];
  const safe=sceneArea();
  const pts=[[bx,by],[bx+bw,by],[bx,by+bh],[bx+bw,by+bh]].map(([px,py])=>new DOMPoint(px,py).matrixTransform(tr));
  const x0=Math.min(...pts.map(q=>q.x)),x1=Math.max(...pts.map(q=>q.x));
  const y0=Math.min(...pts.map(q=>q.y)),y1=Math.max(...pts.map(q=>q.y));
  let dx=0,dy=0;
  if(x1-x0<=safe[2]-safe[0]){
   if(x0<safe[0])dx=safe[0]-x0;
   else if(x1>safe[2])dx=safe[2]-x1;
  }
  if(clampY&&y1-y0<=safe[3]-safe[1]){
   if(y0<safe[1])dy=safe[1]-y0;
   else if(y1>safe[3])dy=safe[3]-y1;
  }
  if(!dx&&!dy)return [bx,by];
  const inv=tr.inverse(),o=new DOMPoint(0,0).matrixTransform(inv),q=new DOMPoint(dx,dy).matrixTransform(inv);
  return [bx+(q.x-o.x),by+(q.y-o.y)];
 }
 // A.card(ctx, x, y, w, h, {title, sub, color, icon, alpha, radius, emphasis, align}) → box with .ports.
 // 自适应文字宽/高防爆框：字号严守 note_min(18) 底线，通过扩宽/扩高杜绝文字压边框或冲出右边界。
 function card(c,x,y,w,h,o={}){
  if (activeGraphic) activeGraphic.isContainer = true;
  const p=standard.palette,dark=standard.theme==="dark",a=o.alpha??1,accent=col(o.color||"ink"),r=o.radius??14;
  const titleStr=o.title!=null&&String(o.title)!==""?String(o.title):"";
  let subStr=o.sub!=null&&String(o.sub)!==""?String(o.sub):"";
  let extraLines=Array.isArray(o.lines)?o.lines.map(v=>String(v??"").trim()).filter(Boolean):[];
  // 单行 lines 且无 sub 且目标高度偏紧凑时，自动降级为紧凑 2 行卡，避免被 rich 布局撑爆到 132px 撞进相邻卡片
  if(!subStr&&extraLines.length===1&&h<112){
   subStr=extraLines[0];
   extraLines=[];
  }
  const isRich=extraLines.length>0;
  const align=o.align==="center"?"center":"left";
  const minText=standard.type.note_min||18;
  const padX=isRich?Math.max(22,Math.min(28,w*0.07)):Math.max(14,Math.min(20,w*0.1));
  const iconSpan=o.icon?42:0;
  const bulletIndent=(isRich&&align==="left")?16:0;
  let boxX=x,boxY=y,boxW=Math.max(24,w),boxH=Math.max(24,h);
  let titleSize=Math.max(minText,o.size||(isRich?22:21));
  let subSize=Math.max(minText,Math.min(titleSize,18));
  let grewX=false,grewY=false;
  const measure=(str,sz,wt=400)=>{c.save();c.font=`${wt} ${sz}px ${FONTS.sans}`;const mw=c.measureText(str).width;c.restore();return mw;};
  const rawAvail=()=>boxW-padX*2-iconSpan-(isRich&&align==="left"?12:0);
  if(titleStr){
   let tw=measure(titleStr,titleSize,600);
   if(tw>rawAvail()&&rawAvail()>0&&titleSize>minText){
    titleSize=Math.max(minText,Math.floor(titleSize*rawAvail()/tw));
    tw=measure(titleStr,titleSize,600);
   }
   if(tw>rawAvail()){
    const needW=Math.ceil(tw+padX*2+iconSpan+14);
    boxX-=(needW-boxW)/2;boxW=needW;grewX=true;
   }
  }
  if(subStr){
   subSize=Math.max(minText,Math.min(subSize,titleSize));
   let sw=measure(subStr,subSize,400);
   if(sw>rawAvail()&&rawAvail()>0&&subSize>minText){
    subSize=Math.max(minText,Math.floor(subSize*rawAvail()/sw));
    sw=measure(subStr,subSize,400);
   }
   if(sw>rawAvail()){
    const needW=Math.ceil(sw+padX*2+iconSpan+8);
    boxX-=(needW-boxW)/2;boxW=needW;grewX=true;
   }
  }
  for(const ln of extraLines){
   const lw=measure(ln,subSize,400)+bulletIndent;
   if(lw>rawAvail()){
    const needW=Math.ceil(lw+padX*2+iconSpan+8);
    boxX-=(needW-boxW)/2;boxW=needW;grewX=true;
   }
  }
  const hasMarker=s=>/^[①②③④⑤⑥⑦⑧⑨⑩0-9•·\-✓✗★►▸]/.test(s);
  const bodyClr=dark?"#d8e1ee":"#3a4a5e";
  const allRows=[];
  if(titleStr)allRows.push({txt:titleStr,sz:titleSize,clr:p.ink,wt:600,kind:"title"});
  if(subStr)allRows.push({txt:subStr,sz:subSize,clr:p.muted,wt:400,kind:"sub"});
  for(const ln of extraLines)allRows.push({txt:ln,sz:subSize,clr:bodyClr,wt:400,kind:"line"});
  const lines=allRows.length;
  let lineGap=isRich?(extraLines.length>=4?30:34):28;
  if(isRich){
   const headH=titleStr?(subStr?74:54):18;
   const needH=Math.ceil(headH+24+extraLines.length*lineGap+14);
   if(boxH<needH){boxH=needH;grewY=true;}
  }else if(lines===1){
   const minH=Math.ceil(allRows[0].sz+22);
   if(boxH<minH){boxH=minH;grewY=true;}
  }else if(lines>=2){
   lineGap=Math.max(24,Math.round((titleSize+subSize)*0.62+4));
   const minH=Math.ceil(lineGap*(lines-1)+titleSize+22);
   if(boxH<minH){boxH=minH;grewY=true;}
  }
  if((grewX||grewY)&&!measuringStageFit){
   const safe=sceneArea(),tr=c.getTransform();
   const origTop=new DOMPoint(x,y).matrixTransform(tr).y;
   const origBot=new DOMPoint(x,y+h).matrixTransform(tr).y;
   const startedInsideY=origTop>=safe[1]-4&&origBot<=safe[3]+4;
   [boxX,boxY]=clampLocalBoxToScene(c,boxX,boxY,boxW,boxH,grewY&&startedInsideY);
  }
  // If A.card floats over an underlying full-bleed map/drama backdrop, retire physically covered map_watermark labels.
  const cardDevCheck=deviceBox(c,boxX,boxY,boxX+boxW,boxY+boxH);
  for(let li=labels.length-1;li>=0;li--){
   const lb=labels[li];
   if(lb.role==="map_watermark"&&Array.isArray(lb.bounds)&&lb.bounds.length===4){
    const iwO=Math.min(lb.bounds[2],cardDevCheck[2])-Math.max(lb.bounds[0],cardDevCheck[0]);
    const ihO=Math.min(lb.bounds[3],cardDevCheck[3])-Math.max(lb.bounds[1],cardDevCheck[1]);
    if(iwO>2&&ihO>2)labels.splice(li,1);
   }
  }
  c.save();c.globalAlpha*=a;
  // Subtle Apple Keynote / Linear glass surface + soft shadow
  inkOff++;
  try{
   c.save();
   c.shadowColor=dark?"rgba(0,0,0,0.36)":"rgba(32,50,71,0.09)";
   c.shadowBlur=dark?20:14;c.shadowOffsetY=dark?8:4;
   rr(c,boxX,boxY,boxW,boxH,r);
   if(dark){
    const g=c.createLinearGradient(boxX,boxY,boxX,boxY+boxH);
    g.addColorStop(0,"rgba(28,39,56,0.92)");g.addColorStop(1,"rgba(15,22,35,0.96)");
    c.fillStyle=g;
   }else{c.fillStyle="#fffdf9";}
   c.fill();
   c.restore();
   rr(c,boxX,boxY,boxW,boxH,r);c.fillStyle=tint(accent,o.emphasis?(dark?.17:.10):(dark?.08:.045));c.fill();
   // Subtle top specular highlight on dark glass cards
   if(dark){
    c.save();c.strokeStyle="rgba(255,255,255,0.11)";c.lineWidth=1;
    c.beginPath();c.moveTo(boxX+r,boxY+1);c.lineTo(boxX+boxW-r,boxY+1);c.stroke();c.restore();
   }
  }finally{inkOff--;}
  rr(c,boxX,boxY,boxW,boxH,r);c.strokeStyle=o.emphasis?accent:tint(accent,dark?.55:.42);c.lineWidth=o.emphasis?1.8:1.25;c.stroke();
  if(isRich&&titleStr){
   // Rich multi-line layout: top bold header with accent pill + divider + spaced body lines
   const headerY=boxY+32;
   const titleX=align==="center"?boxX+boxW/2:(boxX+padX+(o.color&&o.color!=="ink"?14:0));
   if(align==="left"&&o.color&&o.color!=="ink"){
    inkOff++;try{c.save();c.fillStyle=accent;rr(c,boxX+padX,headerY-10,4,20,2);c.fill();c.restore();}finally{inkOff--;}
   }
   noAvoid=true;try{text(c,titleStr,titleX,headerY,titleSize,p.ink,align,"sans",600);labels[labels.length-1].role="card";}finally{noAvoid=false;}
   let divY=boxY+58;
   if(subStr){
    noAvoid=true;try{text(c,subStr,titleX,headerY+26,subSize,p.muted,align,"sans",400);labels[labels.length-1].role="card";}finally{noAvoid=false;}
    divY=boxY+78;
   }
   inkOff++;
   try{
    c.save();c.strokeStyle=dark?"rgba(255,255,255,0.10)":"rgba(32,50,71,0.10)";c.lineWidth=1;
    c.beginPath();c.moveTo(boxX+padX,divY);c.lineTo(boxX+boxW-padX,divY);c.stroke();c.restore();
   }finally{inkOff--;}
   const availBodyH=boxY+boxH-divY-16;
   const totalBodyH=(extraLines.length-1)*lineGap;
   const bodyStartY=divY+Math.max(28,(availBodyH-totalBodyH)/2);
   for(let bi=0;bi<extraLines.length;bi++){
    const ln=extraLines[bi],ly=bodyStartY+bi*lineGap;
    const needDot=align==="left"&&!hasMarker(ln);
    if(needDot){
     inkOff++;try{c.save();c.fillStyle=tint(accent,0.85);c.beginPath();c.arc(boxX+padX+4,ly,3,0,TAU);c.fill();c.restore();}finally{inkOff--;}
    }
    const lx=align==="center"?boxX+boxW/2:(boxX+padX+(needDot?16:0));
    noAvoid=true;try{text(c,ln,lx,ly,subSize,bodyClr,align,"sans",400);labels[labels.length-1].role="card";}finally{noAvoid=false;}
   }
  }else{
   // Classic compact 1–2 line card
   if(o.color&&o.color!=="ink"){
    inkOff++;try{c.save();c.fillStyle=accent;const barW=Math.min(44,boxW*.28);const barX=align==="center"?boxX+(boxW-barW)/2:boxX+padX;rr(c,barX,boxY+1,barW,3,1.5);c.fill();c.restore();}finally{inkOff--;}
   }
   let tx=align==="center"?boxX+boxW/2:boxX+padX;
   if(o.icon){icon(c,o.icon,boxX+padX+15,boxY+boxH/2,30,{color:o.color||"ink"});tx=align==="center"?boxX+padX+42+(boxW-padX*2-42)/2:boxX+padX+42;}
   const cy=boxY+boxH/2;
   const startY=lines>1?cy-lineGap*(lines-1)/2:cy;
   for(let ri=0;ri<allRows.length;ri++){
    const row=allRows[ri];
    noAvoid=true;try{text(c,row.txt,tx,startY+ri*lineGap,row.sz,row.clr,align,"sans",row.wt);labels[labels.length-1].role="card";}finally{noAvoid=false;}
   }
  }
  if(lines>0){
   cardBoxes.push({id:++cardSeq,title:allRows[0].txt.slice(0,30),box:deviceBox(c,boxX,boxY,boxX+boxW,boxY+boxH),alpha:c.globalAlpha});
  }
  if(o.crossed&&!suppressText){
   const cq=clamp(o.crossProgress??1);
   if(cq>0.01){
    const cc=col(o.crossColor||"coral");
    c.save();c.strokeStyle=cc;c.lineWidth=4;c.lineCap="round";
    inkOff++;
    try{
     const q1=clamp(cq*2),q2=clamp(cq*2-1);
     c.beginPath();c.moveTo(boxX+14,boxY+14);c.lineTo(lerp(boxX+14,boxX+boxW-14,q1),lerp(boxY+14,boxY+boxH-14,q1));c.stroke();
     if(q2>0){c.beginPath();c.moveTo(boxX+boxW-14,boxY+14);c.lineTo(lerp(boxX+boxW-14,boxX+14,q2),lerp(boxY+14,boxY+boxH-14,q2));c.stroke();}
    }finally{inkOff--;}
    c.restore();
   }
  }
  c.restore();return boxOf(boxX,boxY,boxW,boxH);}
 // A.container(ctx, x, y, w, h, {label, color, dashed}) → box; .inner is the padded area to place items into.
 function container(c,x,y,w,h,o={}){
  if (activeGraphic) activeGraphic.isContainer = true;
  const p=standard.palette,dark=standard.theme==="dark",a=o.alpha??1,rad=o.radius??14,accent=col(o.color||"ink");
  c.save();c.globalAlpha*=a;
  inkOff++;
  try{
   c.save();
   c.shadowColor=dark?"rgba(0,0,0,0.28)":"rgba(32,50,71,0.06)";
   c.shadowBlur=dark?18:10;c.shadowOffsetY=dark?6:3;
   rr(c,x,y,w,h,rad);
   c.fillStyle=dark?"rgba(19,27,42,0.72)":"#fcfaf5";c.fill();
   c.restore();
   rr(c,x,y,w,h,rad);c.fillStyle=tint(accent,dark?.06:.025);c.fill();
   if(o.label){
    c.save();rr(c,x,y,w,h,rad);c.clip();
    c.fillStyle=tint(accent,dark?.11:.06);c.fillRect(x,y,w,40);
    c.strokeStyle=dark?"rgba(255,255,255,0.08)":"rgba(32,50,71,0.08)";c.lineWidth=1;
    c.beginPath();c.moveTo(x,y+40);c.lineTo(x+w,y+40);c.stroke();
    c.fillStyle=o.color?accent:p.muted;rr(c,x+14,y+13,3.5,14,2);c.fill();
    c.restore();
   }
  }finally{inkOff--;}
  if(o.dashed)c.setLineDash([6,5]);rr(c,x,y,w,h,rad);c.strokeStyle=o.color?tint(accent,dark?.62:.52):(p.hair||p.muted);c.lineWidth=1.25;c.stroke();c.setLineDash([]);
  if(o.label){
   const lbl=String(o.label);
   const lsz=16;
   let ltrack=0.8;
   c.save();c.font=`600 ${lsz}px ${FONTS.eyebrow||FONTS.sans}`;
   const lw=c.measureText(lbl).width+lbl.length*ltrack;
   c.restore();
   const maxLW=Math.max(32,w-40);
   if(lw>maxLW)ltrack=0;
   c.letterSpacing=`${ltrack}px`;
   noAvoid=true;try{text(c,lbl,x+25,y+20.5,lsz,o.color?(dark?tint(accent,0.95):accent):p.muted,"left","eyebrow",600);labels[labels.length-1].role="eyebrow";}finally{noAvoid=false;}
   c.letterSpacing="0px";
  }
  containerBoxes.push({
   id:++cardSeq,
   title:o.label?String(o.label).slice(0,30):"container",
   box:deviceBox(c,x,y,x+w,y+h),
   headerBox:o.label?deviceBox(c,x,y,x+w,y+Math.min(40,h)):null,
   alpha:c.globalAlpha,
  });
  c.restore();const b=boxOf(x,y,w,h);b.inner=[x+18,y+(o.label?50:18),x+w-18,y+h-18];return b;}
 // A.token(ctx, text, cx, cy, {color, filled, size, alpha, family}) → box. A small pill: a word piece, a number, a tag.
 function token(c,value,cx,cy,o={}){
  const p=standard.palette,size=Math.max(18,o.size||18),fam=o.family||"mono",accent=col(o.color||"blue"),a=o.alpha??1;
  c.save();c.font=`500 ${size}px ${FONTS[fam]||FONTS.sans}`;const tw=c.measureText(String(value)).width;c.restore();
  const w=tw+size*1.25,h=size*1.65;
  let x=cx-w/2,y=cy-h/2;
  if(!measuringStageFit){
   [x]=clampLocalBoxToScene(c,x,y,w,h,false);
  }
  const drawCx=x+w/2;
  c.save();c.globalAlpha*=a;rr(c,x,y,w,h,h/2);c.fillStyle=o.filled?accent:tint(accent,standard.theme==="dark"?.18:.10);c.fill();
  rr(c,x,y,w,h,h/2);c.strokeStyle=tint(accent,standard.theme==="dark"?.78:.70);c.lineWidth=1.25;c.stroke();
  noAvoid=true;try{text(c,String(value),drawCx,cy+0.5,size,o.filled?p.paper:(o.textColor?col(o.textColor):p.ink),"center",fam,500);labels[labels.length-1].role="token";}finally{noAvoid=false;}c.restore();
  return boxOf(x,y,w,h);}
 // A.tokens(ctx, items, x, y, {gap, maxWidth, progress, color, size}) lays tokens left to right from (x, y-centre),
 // wrapping at maxWidth; items are strings or {text, color}; progress 0..1 reveals them in order. Returns boxes.
 function tokens(c,items,x,y,o={}){
  const gap=o.gap??10,size=Math.max(18,o.size||18),maxW=o.maxWidth??(standard.composition.scene_bounds[2]-x),n=items.length,out=[];
  let cx=x,cy=y;
  for(let i=0;i<n;i++){const it=typeof items[i]==="object"?items[i]:{text:items[i]};
   c.save();c.font=`300 ${size}px ${FONTS.mono}`;const w=c.measureText(String(it.text)).width+size*1.1;c.restore();
   if(cx>x&&cx+w>x+maxW){cx=x;cy+=size*1.55+gap;}
   const q=o.progress==null?1:clamp(o.progress*n-i);
   if(q>0)out.push(token(c,it.text,cx+w/2,cy+(1-q)*6,{color:it.color||o.color,size,alpha:q,filled:it.filled,family:o.family}));
   else out.push(boxOf(cx,cy-size*.78,w,size*1.55));
   cx+=w+gap;}
  return out;}

 // ---- Arrows and connectors ----------------------------------------------------
 // A.arrow(ctx, x, y, x2, y2, {color, width, bend, head, progress, dash, both, alpha}) → {mid, end, angle}.
 // bend bows the arrow sideways (fraction of its length, + or −); progress 0..1 draws it on.
 function arrow(c,x,y,x2,y2,o={}){
  const color=col(o.color||"ink"),wd=o.width??2,L=Math.hypot(x2-x,y2-y)||1,bend=o.bend||0,hd=o.head??Math.max(9,wd*4.5),prog=clamp(o.progress??1),a=o.alpha??1;
  if(o.id!==undefined)geometryId(o.id);
  const mx=(x+x2)/2-(y2-y)/L*bend*L,my=(y+y2)/2+(x2-x)/L*bend*L;
  const at=q=>[(1-q)*(1-q)*x+2*(1-q)*q*mx+q*q*x2,(1-q)*(1-q)*y+2*(1-q)*q*my+q*q*y2];
  const tan=q=>{const dx=2*(1-q)*(mx-x)+2*q*(x2-mx),dy=2*(1-q)*(my-y)+2*q*(y2-my);return Math.atan2(dy,dx);};
  if(prog<=0)return {mid:at(.5),end:[x,y],angle:tan(0)};
  const end=at(prog),ang=tan(prog),N=Math.max(8,Math.ceil(L/12)),stop=Math.max(0,prog-hd*.55/L);
  c.save();c.globalAlpha*=a;c.strokeStyle=color;c.fillStyle=color;c.lineWidth=wd;c.lineCap="round";c.lineJoin="round";if(o.dash)c.setLineDash(o.dash);
  c.beginPath();const s=o.both?Math.min(stop,hd*.55/L):0;let p0=at(s);c.moveTo(p0[0],p0[1]);for(let i=1;i<=N;i++){const q=s+(stop-s)*i/N;const p=at(q);c.lineTo(p[0],p[1]);}c.stroke();c.setLineDash([]);
  const headAt=(px,py,an)=>{c.beginPath();c.moveTo(px,py);c.lineTo(px-hd*Math.cos(an-.36),py-hd*Math.sin(an-.36));c.quadraticCurveTo(px-hd*.62*Math.cos(an),py-hd*.62*Math.sin(an),px-hd*Math.cos(an+.36),py-hd*Math.sin(an+.36));c.closePath();c.fill();};
  headAt(end[0],end[1],ang);if(o.both&&prog>=1)headAt(x,y,tan(0)+Math.PI);
  c.restore();
  if(o.id!==undefined)geometry[o.id]={
   type:bend===0?"arrow":"curved-arrow",points:[devicePoint(c,[x,y]),devicePoint(c,end)],alpha:c.globalAlpha*clamp(a)
  };
  const midPt=at(.5);
  if(o.label&&prog>=.85){
   label(c,String(o.label),midPt[0],midPt[1],{side:o.labelSide||"above",size:o.labelSize||18,color:col(o.labelColor||"muted")});
  }
  return {mid:midPt,end,angle:ang};}
 // A.connect(ctx, boxA, boxB, {color, bend, progress, gap, label}) arrow from the edge of one box to the edge of another.
 function connect(c,A1,B1,o={}){
  const ax=A1.cx??A1.x,ay=A1.cy??A1.y,bx=B1.cx??B1.x,by=B1.cy??B1.y,g=o.gap??8;
  const edge=(b,tx,ty)=>{if(b.w==null)return [b.x,b.y];const dx=tx-b.cx,dy=ty-b.cy;const sx=dx?(b.w/2)/Math.abs(dx):Infinity,sy=dy?(b.h/2)/Math.abs(dy):Infinity,s=Math.min(sx,sy);return [b.cx+dx*s,b.cy+dy*s];};
  let [x0,y0]=edge(A1,bx,by),[x1,y1]=edge(B1,ax,ay);const L=Math.hypot(x1-x0,y1-y0)||1;
  x0+=(x1-x0)/L*g;y0+=(y1-y0)/L*g;x1-=(x1-x0)/L*g;y1-=(y1-y0)/L*g;
  const r=arrow(c,x0,y0,x1,y1,o);
  if(o.label&&(o.progress??1)>=.95)label(c,String(o.label),r.mid[0],r.mid[1],{side:o.labelSide||"above",size:18,color:col(o.labelColor||"muted")});
  return r;}
 // A.path(ctx, [[x,y],...], {id, plane, color, width, progress, smooth, close, dash, alpha}).
 function path(c,pts,o={}){
  const tracked=o.id!==undefined;
  if(tracked){
   geometryId(o.id);
   if(!Array.isArray(pts)||pts.length<2||!pts.every(finitePoint)||!Number.isFinite(o.width??2.5)||(o.width??2.5)<=0)
    throw Error("A.path with id needs finite points and a positive stroke width");
  }
  if(!pts||pts.length<2)return null;const color=col(o.color||"ink"),prog=clamp(o.progress??1);
  if(o.plane){
   pts=pts.map(([x,y])=>o.plane.P(x,y));
   if(!pts.every(finitePoint))throw Error("A.path plane transform must return finite [x,y] points");
  }
  let P=pts;if(o.smooth){P=[];const n=pts.length;for(let i=0;i<n-1;i++){const p0=pts[Math.max(0,i-1)],p1=pts[i],p2=pts[i+1],p3=pts[Math.min(n-1,i+2)];
   for(let k=0;k<12;k++){const t=k/12,t2=t*t,t3=t2*t;P.push([.5*(2*p1[0]+(-p0[0]+p2[0])*t+(2*p0[0]-5*p1[0]+4*p2[0]-p3[0])*t2+(-p0[0]+3*p1[0]-3*p2[0]+p3[0])*t3),.5*(2*p1[1]+(-p0[1]+p2[1])*t+(2*p0[1]-5*p1[1]+4*p2[1]-p3[1])*t2+(-p0[1]+3*p1[1]-3*p2[1]+p3[1])*t3)]);}}P.push(pts[n-1]);}
  const closed=o.close&&prog>=1;
  if(tracked&&P.length+Number(Boolean(closed))>1024)throw Error("A.path with id needs at most 1024 drawn points including smoothing and closure");
  let total=0;const seg=[];for(let i=1;i<P.length;i++){const d=Math.hypot(P[i][0]-P[i-1][0],P[i][1]-P[i-1][1]);seg.push(d);total+=d;}
  let left=total*prog;c.save();c.globalAlpha*=(o.alpha??1);c.strokeStyle=color;c.lineWidth=o.width??2.5;c.lineCap="round";c.lineJoin="round";if(o.dash)c.setLineDash(o.dash);
  c.beginPath();c.moveTo(P[0][0],P[0][1]);let end=P[0];
  const drawn=tracked?[end]:null;
  for(let i=1;i<P.length&&left>0;i++){
   const d=seg[i-1];
   if(d<=left){end=P[i];left-=d;}else{const q=left/d;end=[lerp(P[i-1][0],P[i][0],q),lerp(P[i-1][1],P[i][1],q)];left=0;}
   c.lineTo(end[0],end[1]);
   if(drawn)drawn.push(end);
  }
  if(closed)c.closePath();
  c.stroke();
  if(drawn){
   if(closed)drawn.push(P[0]);
   const stroke=parseColor(c.strokeStyle);
   const visible=!clipActive&&(stroke?.[3]??0)*c.globalAlpha>=.95
    &&c.globalCompositeOperation==="source-over"&&c.getLineDash().length===0;
   geometry[o.id]={type:"curve",points:drawn.map(point=>devicePoint(c,point)),alpha:c.globalAlpha,stroke_visible:visible};
  }
  c.setLineDash([]);
  if(o.fill&&prog>=1){c.globalAlpha*=o.fillAlpha??.12;c.fillStyle=col(o.fill);c.fill();}
  c.restore();return {end,length:total};}

 // ---- Icons (24-unit line icons, one stroke weight) ------------------------------
 const ICONS={
  terminal:c=>{rr(c,2,4,20,16,2.5);c.stroke();c.beginPath();c.moveTo(6,9);c.lineTo(9.5,12);c.lineTo(6,15);c.moveTo(11.5,15.5);c.lineTo(17,15.5);c.stroke();},
  document:c=>{c.beginPath();c.moveTo(5,2.5);c.lineTo(14.5,2.5);c.lineTo(19.5,7.5);c.lineTo(19.5,21.5);c.lineTo(5,21.5);c.closePath();c.moveTo(14.5,2.5);c.lineTo(14.5,7.5);c.lineTo(19.5,7.5);c.moveTo(8.5,12);c.lineTo(16,12);c.moveTo(8.5,15.5);c.lineTo(16,15.5);c.moveTo(8.5,19);c.lineTo(13,19);c.stroke();},
  gear:c=>{c.beginPath();for(let i=0;i<8;i++){const a=i*Math.PI/4;c.moveTo(12+Math.cos(a)*7.5,12+Math.sin(a)*7.5);c.lineTo(12+Math.cos(a)*10,12+Math.sin(a)*10);}c.stroke();c.beginPath();c.arc(12,12,7.2,0,Math.PI*2);c.stroke();c.beginPath();c.arc(12,12,2.8,0,Math.PI*2);c.stroke();},
  database:c=>{c.beginPath();c.ellipse(12,5.5,7.5,2.8,0,0,Math.PI*2);c.stroke();c.beginPath();c.moveTo(4.5,5.5);c.lineTo(4.5,18.5);c.ellipse(12,18.5,7.5,2.8,0,Math.PI,0,true);c.lineTo(19.5,5.5);c.stroke();c.beginPath();c.ellipse(12,12,7.5,2.8,0,0,Math.PI);c.stroke();},
  globe:c=>{c.beginPath();c.arc(12,12,9.5,0,Math.PI*2);c.stroke();c.beginPath();c.ellipse(12,12,4,9.5,0,0,Math.PI*2);c.moveTo(2.5,12);c.lineTo(21.5,12);c.moveTo(4,7);c.lineTo(20,7);c.moveTo(4,17);c.lineTo(20,17);c.stroke();},
  lock:c=>{rr(c,4.5,10.5,15,11,2);c.stroke();c.beginPath();c.moveTo(8,10.5);c.lineTo(8,7.5);c.arc(12,7.5,4,Math.PI,0);c.lineTo(16,10.5);c.moveTo(12,14.5);c.lineTo(12,17.5);c.stroke();},
  person:c=>{c.beginPath();c.arc(12,7.5,4,0,Math.PI*2);c.stroke();c.beginPath();c.moveTo(4,21.5);c.quadraticCurveTo(4.5,13.5,12,13.5);c.quadraticCurveTo(19.5,13.5,20,21.5);c.stroke();},
  robot:c=>{rr(c,5,7,14,11,3);c.stroke();c.beginPath();c.moveTo(12,7);c.lineTo(12,3.5);c.moveTo(9,12);c.lineTo(9,13);c.moveTo(15,12);c.lineTo(15,13);c.moveTo(9.5,15.5);c.lineTo(14.5,15.5);c.moveTo(5,12.5);c.lineTo(3,12.5);c.moveTo(19,12.5);c.lineTo(21,12.5);c.moveTo(8.5,18);c.lineTo(8.5,21);c.moveTo(15.5,18);c.lineTo(15.5,21);c.stroke();c.beginPath();c.arc(12,3,1.2,0,Math.PI*2);c.stroke();},
  arm:c=>{c.beginPath();c.moveTo(3,21.5);c.lineTo(11,21.5);c.moveTo(7,21.5);c.lineTo(7,17);c.lineTo(10,9);c.lineTo(17,6);c.moveTo(17,6);c.lineTo(20.5,4);c.moveTo(17,6);c.lineTo(20.5,9);c.stroke();c.beginPath();c.arc(7,17,1.8,0,Math.PI*2);c.moveTo(11.8,9);c.arc(10,9,1.8,0,Math.PI*2);c.stroke();},
  chip:c=>{rr(c,6,6,12,12,1.5);c.stroke();c.beginPath();for(const k of [9,12,15]){c.moveTo(k,6);c.lineTo(k,3);c.moveTo(k,18);c.lineTo(k,21);c.moveTo(6,k);c.lineTo(3,k);c.moveTo(18,k);c.lineTo(21,k);}c.stroke();rr(c,9.5,9.5,5,5,1);c.stroke();},
  cloud:c=>{c.beginPath();c.moveTo(7,18.5);c.quadraticCurveTo(2.5,18.5,2.5,14.5);c.quadraticCurveTo(2.5,10.5,6.8,10.3);c.quadraticCurveTo(7.8,5,13,5);c.quadraticCurveTo(18,5,18.8,10.2);c.quadraticCurveTo(21.5,10.8,21.5,14.4);c.quadraticCurveTo(21.5,18.5,17,18.5);c.closePath();c.stroke();},
  search:c=>{c.beginPath();c.arc(10,10,6.5,0,Math.PI*2);c.stroke();c.beginPath();c.moveTo(14.8,14.8);c.lineTo(21,21);c.stroke();},
  chat:c=>{c.beginPath();c.moveTo(4,4.5);c.lineTo(20,4.5);c.quadraticCurveTo(21.5,4.5,21.5,6);c.lineTo(21.5,15);c.quadraticCurveTo(21.5,16.5,20,16.5);c.lineTo(10,16.5);c.lineTo(5.5,20.5);c.lineTo(5.5,16.5);c.lineTo(4,16.5);c.quadraticCurveTo(2.5,16.5,2.5,15);c.lineTo(2.5,6);c.quadraticCurveTo(2.5,4.5,4,4.5);c.stroke();c.beginPath();c.moveTo(7,9);c.lineTo(17,9);c.moveTo(7,12.5);c.lineTo(13.5,12.5);c.stroke();},
  code:c=>{c.beginPath();c.moveTo(8,6.5);c.lineTo(2.5,12);c.lineTo(8,17.5);c.moveTo(16,6.5);c.lineTo(21.5,12);c.lineTo(16,17.5);c.moveTo(13.5,4.5);c.lineTo(10.5,19.5);c.stroke();},
  folder:c=>{c.beginPath();c.moveTo(2.5,6);c.quadraticCurveTo(2.5,4.5,4,4.5);c.lineTo(9,4.5);c.lineTo(11,7);c.lineTo(20,7);c.quadraticCurveTo(21.5,7,21.5,8.5);c.lineTo(21.5,18);c.quadraticCurveTo(21.5,19.5,20,19.5);c.lineTo(4,19.5);c.quadraticCurveTo(2.5,19.5,2.5,18);c.closePath();c.stroke();},
  book:c=>{c.beginPath();c.moveTo(12,6);c.quadraticCurveTo(8,3.5,2.5,4.5);c.lineTo(2.5,19);c.quadraticCurveTo(8,18,12,20.5);c.quadraticCurveTo(16,18,21.5,19);c.lineTo(21.5,4.5);c.quadraticCurveTo(16,3.5,12,6);c.lineTo(12,20.5);c.stroke();},
  eye:c=>{c.beginPath();c.moveTo(2,12);c.quadraticCurveTo(12,2.5,22,12);c.quadraticCurveTo(12,21.5,2,12);c.stroke();c.beginPath();c.arc(12,12,3.4,0,Math.PI*2);c.stroke();},
  camera:c=>{c.beginPath();c.moveTo(2.5,8);c.lineTo(7,8);c.lineTo(9,5);c.lineTo(15,5);c.lineTo(17,8);c.lineTo(21.5,8);c.lineTo(21.5,19);c.lineTo(2.5,19);c.closePath();c.stroke();c.beginPath();c.arc(12,13,3.8,0,Math.PI*2);c.stroke();},
  check:c=>{c.beginPath();c.moveTo(4,12.5);c.lineTo(9.5,18);c.lineTo(20,6.5);c.stroke();},
  cross:c=>{c.beginPath();c.moveTo(5.5,5.5);c.lineTo(18.5,18.5);c.moveTo(18.5,5.5);c.lineTo(5.5,18.5);c.stroke();},
  warning:c=>{c.beginPath();c.moveTo(12,3);c.lineTo(22,20.5);c.lineTo(2,20.5);c.closePath();c.moveTo(12,9.5);c.lineTo(12,14.5);c.stroke();c.beginPath();c.arc(12,17.6,.6,0,Math.PI*2);c.stroke();},
  bulb:c=>{c.beginPath();c.moveTo(9,17);c.quadraticCurveTo(9,14.5,7.2,12.8);c.arc(12,9,6.2,Math.PI*.78,Math.PI*.22);c.quadraticCurveTo(15,14.5,15,17);c.closePath();c.moveTo(9.5,20);c.lineTo(14.5,20);c.stroke();},
  clock:c=>{c.beginPath();c.arc(12,12,9.5,0,Math.PI*2);c.stroke();c.beginPath();c.moveTo(12,6.5);c.lineTo(12,12);c.lineTo(16,14);c.stroke();},
  chart:c=>{c.beginPath();c.moveTo(3,3);c.lineTo(3,21);c.lineTo(21,21);c.moveTo(7,17);c.lineTo(7,13);c.moveTo(11.5,17);c.lineTo(11.5,8);c.moveTo(16,17);c.lineTo(16,11);c.stroke();},
  flask:c=>{c.beginPath();c.moveTo(9,2.5);c.lineTo(15,2.5);c.moveTo(10,2.5);c.lineTo(10,9);c.lineTo(4,19);c.quadraticCurveTo(3,21.5,6,21.5);c.lineTo(18,21.5);c.quadraticCurveTo(21,21.5,20,19);c.lineTo(14,9);c.lineTo(14,2.5);c.moveTo(6.5,15);c.lineTo(17.5,15);c.stroke();},
  network:c=>{const P=[[12,4],[4.5,18],[19.5,18],[12,12.5]];c.beginPath();c.moveTo(12,4);c.lineTo(12,12.5);c.lineTo(4.5,18);c.moveTo(12,12.5);c.lineTo(19.5,18);c.stroke();for(const [x,y] of P){c.beginPath();c.arc(x,y,2.4,0,Math.PI*2);c.stroke();}},
  sandbox:c=>{c.beginPath();c.moveTo(12,2.5);c.lineTo(20.5,7);c.lineTo(20.5,17);c.lineTo(12,21.5);c.lineTo(3.5,17);c.lineTo(3.5,7);c.closePath();c.moveTo(3.5,7);c.lineTo(12,11.5);c.lineTo(20.5,7);c.moveTo(12,11.5);c.lineTo(12,21.5);c.stroke();},
  key:c=>{c.beginPath();c.arc(7.5,12,4.5,0,Math.PI*2);c.stroke();c.beginPath();c.moveTo(12,12);c.lineTo(21.5,12);c.moveTo(18,12);c.lineTo(18,15.5);c.moveTo(21,12);c.lineTo(21,14.5);c.stroke();},
  server:c=>{rr(c,3,3.5,18,7,1.5);c.stroke();rr(c,3,13.5,18,7,1.5);c.stroke();c.beginPath();c.moveTo(6.5,7);c.lineTo(8,7);c.moveTo(6.5,17);c.lineTo(8,17);c.stroke();},
  hand:c=>{c.beginPath();c.moveTo(7,13);c.lineTo(7,6);c.quadraticCurveTo(8.5,4.5,10,6);c.lineTo(10,11);c.lineTo(10,4);c.quadraticCurveTo(11.5,2.5,13,4);c.lineTo(13,11);c.lineTo(13,5);c.quadraticCurveTo(14.5,3.5,16,5);c.lineTo(16,12);c.lineTo(16,8);c.quadraticCurveTo(17.5,6.5,19,8);c.lineTo(19,15);c.quadraticCurveTo(19,21.5,13,21.5);c.quadraticCurveTo(8,21.5,5.5,17);c.lineTo(3.5,13.5);c.quadraticCurveTo(4.5,11.5,7,13);c.stroke();},
  play:c=>{c.beginPath();c.arc(12,12,9.5,0,Math.PI*2);c.stroke();c.beginPath();c.moveTo(10,8);c.lineTo(16,12);c.lineTo(10,16);c.closePath();c.stroke();},
  layers:c=>{c.beginPath();c.moveTo(12,3);c.lineTo(21.5,8);c.lineTo(12,13);c.lineTo(2.5,8);c.closePath();c.moveTo(2.5,12);c.lineTo(12,17);c.lineTo(21.5,12);c.moveTo(2.5,16);c.lineTo(12,21);c.lineTo(21.5,16);c.stroke();},
 };
 // A.icon(ctx, name, cx, cy, size=40, {color, width, alpha}) → box. Names: A.ICON_NAMES.
 function icon(c,name,cx,cy,size=40,o={}){
  const f=ICONS[name];const s=size/24;
  c.save();c.globalAlpha*=(o.alpha??1);c.translate(cx-size/2,cy-size/2);c.scale(s,s);c.strokeStyle=col(o.color||"ink");c.lineWidth=(o.width??Math.max(1.5,Math.min(2.2,size/22)))/s;c.lineCap="round";c.lineJoin="round";
  if(f)f(c);else{rr(c,3,3,18,18,3);c.stroke();}
  c.restore();if(!f)checks.push({kind:"unknown_icon",name:String(name)});return boxOf(cx-size/2,cy-size/2,size,size);}

 // ---- Figures: humanoid and robot arm ------------------------------------------
 // A.figure(ctx, x, footY, height, {kind:"person"|"robot", color, arms:[l,r], elbows:[l,r], legs:[l,r], lean, alpha})
 // A proportioned figure (not a stick man): shaded torso and limbs, joints for robots. Angles in radians, 0 = hanging down,
 // positive = forward/outward. Returns {head:[x,y], hands:[[x,y],[x,y]], box}.
 function figure(c,x,fy,h,o={}){
  if(x&&typeof x==="object"&&!Array.isArray(x)){o=x;x=0;fy=0;h=o.height||200;}
  if(o.fit&&!o.reach){const base={...o,fit:null};return fitInto(c,o.fit,()=>figure(c,0,0,100,base).box,(k,dx,dy)=>figure(c,dx,dy,100*k,base));}
  const p=standard.palette,robot=o.kind==="robot",ink=col(o.color||"ink"),fillC=tint(ink,standard.theme==="dark"?.22:.12),u=h/7.6,a=o.alpha??1;
  const lean=o.lean||0,arms=o.arms||[.18,.18],elb=o.elbows||[.25,.25],legs=o.legs||[.06,.06];
  const hip=[x,fy-u*3.6],sh=[x+Math.sin(lean)*u*2.6,hip[1]-u*2.55],head=[sh[0]+Math.sin(lean)*u*.4,sh[1]-u*1.05];
  c.save();c.globalAlpha*=a;c.lineCap="round";c.lineJoin="round";
  const limb=(a0,b0,w)=>{c.beginPath();c.moveTo(a0[0],a0[1]);c.lineTo(b0[0],b0[1]);c.strokeStyle=ink;c.lineWidth=w+2.4;c.stroke();c.strokeStyle=p.paper;c.lineWidth=w;c.stroke();c.strokeStyle=fillC;c.stroke();};
  const seg=(o0,len,ang,side)=>[o0[0]+Math.sin(ang)*len*side,o0[1]+Math.cos(ang)*len];
  const hands=[];
  // back leg/arm first, then torso, then front.
  for(const side of [-1,1]){const hipS=[hip[0]+side*u*.35,hip[1]];const knee=seg(hipS,u*1.8,legs[side<0?0:1],side),foot=seg(knee,u*1.8,legs[side<0?0:1]*.4,side);limb(hipS,knee,u*.62);limb(knee,foot,u*.55);
   c.beginPath();c.moveTo(foot[0]-u*.2,foot[1]);c.lineTo(foot[0]+u*.55*(side<0?-1:1),foot[1]);c.strokeStyle=ink;c.lineWidth=u*.42;c.stroke();if(robot){dot(c,knee[0],knee[1],u*.22,p.paper);c.beginPath();c.arc(knee[0],knee[1],u*.22,0,TAU);c.strokeStyle=ink;c.lineWidth=1.5;c.stroke();}}
  // torso
  c.beginPath();const tw=u*1.05,hw=u*.75;c.moveTo(sh[0]-tw,sh[1]+u*.1);c.quadraticCurveTo(sh[0],sh[1]-u*.25,sh[0]+tw,sh[1]+u*.1);c.lineTo(hip[0]+hw,hip[1]+u*.2);c.quadraticCurveTo(hip[0],hip[1]+u*.45,hip[0]-hw,hip[1]+u*.2);c.closePath();
  c.fillStyle=p.paper;c.fill();c.fillStyle=fillC;c.fill();c.strokeStyle=ink;c.lineWidth=2;c.stroke();
  if(robot){c.beginPath();c.moveTo(sh[0]-tw*.55,sh[1]+u*.9);c.lineTo(sh[0]+tw*.55,sh[1]+u*.9);c.strokeStyle=tint(ink,.45);c.lineWidth=1.5;c.stroke();}
  for(const side of [-1,1]){const i=side<0?0:1,shS=[sh[0]+side*tw*.92,sh[1]+u*.3];const el=seg(shS,u*1.45,arms[i],side),hd=seg(el,u*1.35,arms[i]+elb[i],side);limb(shS,el,u*.5);limb(el,hd,u*.44);
   hands.push(hd);c.beginPath();c.arc(hd[0],hd[1],u*.3,0,TAU);c.fillStyle=p.paper;c.fill();c.strokeStyle=ink;c.lineWidth=1.6;c.stroke();
   if(robot){for(const j of [shS,el]){c.beginPath();c.arc(j[0],j[1],u*.2,0,TAU);c.fillStyle=p.paper;c.fill();c.strokeStyle=ink;c.lineWidth=1.5;c.stroke();}}}
  // neck + head
  c.beginPath();c.moveTo(sh[0],sh[1]-u*.1);c.lineTo(head[0],head[1]+u*.55);c.strokeStyle=ink;c.lineWidth=u*.32;c.stroke();
  if(robot){rr(c,head[0]-u*.62,head[1]-u*.7,u*1.24,u*1.3,u*.32);c.fillStyle=p.paper;c.fill();c.fillStyle=fillC;c.fill();c.strokeStyle=ink;c.lineWidth=2;c.stroke();
   rr(c,head[0]-u*.42,head[1]-u*.22,u*.84,u*.3,u*.15);c.fillStyle=col(o.visor||"blue");c.fill();}
  else{c.beginPath();c.arc(head[0],head[1],u*.62,0,TAU);c.fillStyle=p.paper;c.fill();c.fillStyle=fillC;c.fill();c.strokeStyle=ink;c.lineWidth=2;c.stroke();}
  c.restore();
  return {head:xy(head),hands:hands.map(xy),shoulder:xy(sh),hip:xy(hip),box:[x-u*2.2,head[1]-u*.8,x+u*2.2,fy+u*.1]};}
 // A.robotArm(ctx, baseX, baseY, {angles:[a1,a2,a3], lengths:[l1,l2,l3], grip:0..1, color, scale, alpha})
 // An articulated arm on a base plate; angles in radians (a1 from straight up, each next relative to the previous link).
 // Returns {tip:[x,y], joints:[[x,y]...], box}.
 function robotArm(c,bx,by,o={}){
  if(bx&&typeof bx==="object"&&!Array.isArray(bx)){o=bx;bx=0;by=0;}
  if(o.fit){const base={...o,fit:null};return fitInto(c,o.fit,()=>robotArm(c,0,0,{...base,scale:1}).box,(k,dx,dy)=>robotArm(c,dx,dy,{...base,scale:k,lengths:o.lengths?o.lengths.map(v=>v*k):undefined}));}
  const p=standard.palette,ink=col(o.color||"ink"),k=o.scale||1,L=o.lengths||[150*k,120*k,46*k],grip=clamp(o.grip??.6),a=o.alpha??1;
  // reach: [x, y] puts the gripper's grip centre (the point between the fingers) exactly there, approaching from the
  // direction `approach` (radians, 0 up, π/2 right, π down; default straight down). Two-link inverse kinematics, so
  // the author never guesses joint angles (vla 11-05: arms passed through the rock/cup they should hold, 30+ versions).
  let A3=o.angles||[.35,.9,.5],reachError=null;
  if(Array.isArray(o.reach)&&o.reach.length===2){
   const th=o.approach??Math.PI,d=[Math.sin(th),-Math.cos(th)],reachIn=(4+13)*k,flr=26*k;  // grip centre: 4k past the wrist end + half a finger
   const W=[o.reach[0]-d[0]*(L[2]+reachIn),o.reach[1]-d[1]*(L[2]+reachIn)],J0=[bx,by-24*k];
   let dx=W[0]-J0[0],dy=W[1]-J0[1],D=Math.hypot(dx,dy);const Dc=Math.min(L[0]+L[1]-1e-3,Math.max(Math.abs(L[0]-L[1])+1e-3,D));
   const base=Math.atan2(dx,-dy),c2=(Dc*Dc-L[0]*L[0]-L[1]*L[1])/(2*L[0]*L[1]),q2=(o.elbow==="down"?-1:1)*Math.acos(Math.max(-1,Math.min(1,c2)));
   const a1=base-Math.atan2(L[1]*Math.sin(q2),L[0]+L[1]*Math.cos(q2));A3=[a1,q2,th-a1-q2];
   if(Dc!==D)reachError=Math.round(Math.abs(D-Dc));void flr;
  }
  const fillC=tint(ink,standard.theme==="dark"?.2:.1);
  c.save();c.globalAlpha*=a;c.lineJoin="round";c.lineCap="round";
  // base
  c.beginPath();c.moveTo(bx-52*k,by);c.lineTo(bx+52*k,by);c.lineTo(bx+34*k,by-24*k);c.lineTo(bx-34*k,by-24*k);c.closePath();c.fillStyle=p.paper;c.fill();c.fillStyle=fillC;c.fill();c.strokeStyle=ink;c.lineWidth=2;c.stroke();
  hairline(c,bx-80*k,by,bx+80*k,by);
  const J=[[bx,by-24*k]];let ang=0;const widths=[24*k,19*k,14*k];
  for(let i=0;i<3;i++){ang+=A3[i];const s=J[i];J.push([s[0]+Math.sin(ang)*L[i],s[1]-Math.cos(ang)*L[i]]);}
  for(let i=0;i<2;i++){const s=J[i],e=J[i+1],w=widths[i];const dx=e[0]-s[0],dy=e[1]-s[1],l=Math.hypot(dx,dy)||1,nx=-dy/l*w/2,ny=dx/l*w/2;
   c.beginPath();c.moveTo(s[0]+nx,s[1]+ny);c.lineTo(e[0]+nx,e[1]+ny);c.arc(e[0],e[1],w/2,Math.atan2(ny,nx),Math.atan2(-ny,-nx));c.lineTo(s[0]-nx,s[1]-ny);c.arc(s[0],s[1],w/2,Math.atan2(-ny,-nx),Math.atan2(ny,nx));c.closePath();
   c.fillStyle=p.paper;c.fill();c.fillStyle=fillC;c.fill();c.strokeStyle=ink;c.lineWidth=2;c.stroke();}
  // wrist + gripper
  const w0=J[2],w1=J[3],gx=w1[0],gy=w1[1],gang=Math.atan2(w1[1]-w0[1],w1[0]-w0[0]);
  const open=(5+14*grip)*k,fl=26*k;
  // Wrist link, palm and two fingers as outlined solids in the local frame of the last link.
  c.save();c.translate(w0[0],w0[1]);c.rotate(gang);const wl=Math.hypot(gx-w0[0],gy-w0[1]);
  const solid=(x,y,w,h,r)=>{rr(c,x,y,w,h,r);c.fillStyle=p.paper;c.fill();c.fillStyle=fillC;c.fill();c.strokeStyle=ink;c.lineWidth=2;c.stroke();};
  solid(0,-6*k,wl,12*k,4*k);
  solid(wl-3*k,-(open+9*k),9*k,2*(open+9*k),3*k);
  for(const s of [1,-1]){solid(wl+4*k,s>0?open:-open-6*k,fl,6*k,3*k);}
  c.restore();
  for(const j of J.slice(0,3)){c.beginPath();c.arc(j[0],j[1],9*k,0,TAU);c.fillStyle=p.paper;c.fill();c.strokeStyle=ink;c.lineWidth=2;c.stroke();dot(c,j[0],j[1],3*k,ink);}
  c.restore();
  const tip=[gx+Math.cos(gang)*fl*.8,gy+Math.sin(gang)*fl*.8],xs=J.map(q=>q[0]).concat([tip[0],bx-52*k,bx+52*k]),ys=J.map(q=>q[1]).concat([tip[1],by]);
  const gc=[gx+Math.cos(gang)*(4*k+fl/2),gy+Math.sin(gang)*(4*k+fl/2)];
  const out={tip:xy(tip),grip_center:xy(gc),jaw:Math.round(2*open),joints:J.map(xy),box:[Math.min(...xs)-14*k,Math.min(...ys)-14*k,Math.max(...xs)+14*k,Math.max(...ys)]};
  if(reachError!==null)out.reach_error=reachError;   // the target was this many px out of reach
  return out;}

 // ---- Charts --------------------------------------------------------------------
 // A.axes(ctx, [x0,y0,x1,y1], {x:[min,max], y:[min,max], xTicks, yTicks, xLabel, yLabel, grid, format, progress})
 // Draws axes with ticks/labels at least 18 px; returns {X(v), Y(v), box}. xTicks/yTicks: an array of values or a count.
 // A box is [left, top, right, bottom]; one written bottom-first (vla 11-05: [x0, 520, x1, 190] drew an upside-down
 // chart that passed review) is put the right way round.
 function normBox(b){return Array.isArray(b)&&b.length===4?[Math.min(b[0],b[2]),Math.min(b[1],b[3]),Math.max(b[0],b[2]),Math.max(b[1],b[3])]:b;}
 function axes(c,box,o={}){
  if(!Array.isArray(box)||box.length!==4||!box.every(Number.isFinite)){
   throw Error("A.axes box must be a finite [x0, y0, x1, y1] array (e.g. [140, 175, 1140, 505])");
  }
  if(box[2]<box[0]||(box[3]<box[1]&&box[3]<130)){
   throw Error(`A.axes box [${box.join(",")}] must be corners [x0, y0, x1, y1] with x0 < x1 and y0 < y1 — NOT [x, y, width, height]! Example: [130, 345, 610, 505]`);
  }
  box=normBox(box);
  const p=standard.palette,xr=o.x||o.xRange||o.xlim||o.xDomain||[0,1],yr=o.y||o.yRange||o.ylim||o.yDomain||[0,1],fmt=o.format||(v=>String(+v.toFixed(2))),q=clamp(o.progress??1);
  let [x0,y0,x1,y1]=box;
  if(x1-x0<40||y1-y0<40){
   throw Error(`A.axes box [${box.join(",")}] must have width>=40 and height>=40 with y0 < y1 (e.g. [140, 175, 1140, 505])`);
  }
  const ticks=(t,r)=>{
   if(Array.isArray(t))return t;
   if(t===0)return [];
   if(typeof t==="number"&&Number.isFinite(t)&&t>0&&!Number.isInteger(t)){
    // 允许 LLM 传小数步长（如 xTicks: 0.2, yTicks: 0.1），按步长生成对齐刻度（上限 12 个）
    const lo=Math.min(r[0],r[1]),hi=Math.max(r[0],r[1]);
    let step=t;while((hi-lo)/step>12)step*=2;
    const out=[];
    for(let k=Math.ceil(lo/step-1e-9);k<=Math.floor(hi/step+1e-9)&&out.length<14;k++){
     const v=+(k*step).toFixed(6);
     if(v>=lo-1e-9&&v<=hi+1e-9)out.push(Math.abs(v)<1e-9?0:v);
    }
    return out.length?out:[lo,hi];
   }
   const n=Math.max(1,Math.round(t||4));
   return Array.from({length:n+1},(_,i)=>r[0]+(r[1]-r[0])*i/n);
  };
  const xt=ticks(o.xTicks,xr),yt=ticks(o.yTicks,yr);
  // 若 x0 过于靠近左安全边界，左侧纵轴刻度文字会被 auto-fit 右推撞上 y 轴线；自动为纵轴刻度预留最小左槽宽度
  if(yt.length&&!measuringStageFit){
   c.save();c.font=`500 18px ${FONTS.mono}`;
   const maxYW=Math.max(0,...yt.map(v=>c.measureText(fmt(v)).width));
   c.restore();
   const minLeft=(standard.composition.scene_bounds[0]||64)+Math.ceil(maxYW)+16;
   if(x0<minLeft&&x1-minLeft>=80){x0=minLeft;box=[x0,y0,x1,y1];}
  }
  // equal: true -> 强制 X/Y 同像素比例尺（用于几何、光学反射、圆、切线法线垂直等需要保角保形的 2D 场景）
  if(o.equal){
   const spanX=Math.abs(xr[1]-xr[0])||1,spanY=Math.abs(yr[1]-yr[0])||1;
   const u=Math.min((x1-x0)/spanX,(y1-y0)/spanY);
   const wEq=spanX*u,hEq=spanY*u,cx0=(x0+x1)/2,cy0=(y0+y1)/2;
   x0=cx0-wEq/2;x1=cx0+wEq/2;y0=cy0-hEq/2;y1=cy0+hEq/2;
   box=[x0,y0,x1,y1];
  }
  const X=v=>x0+(v-xr[0])/(xr[1]-xr[0]||1)*(x1-x0),Y=v=>y1-(v-yr[0])/(yr[1]-yr[0]||1)*(y1-y0);
  c.save();
  if(o.grid!==false)for(const v of yt){if(v===yr[0])continue;hairline(c,x0,Y(v),lerp(x0,x1,q),Y(v),.55);}
  line(c,x0,y1,lerp(x0,x1,q),y1,p.ink,1.5);line(c,x0,y1,x0,lerp(y1,y0,q),p.ink,1.5);
  c.restore();
  if(q>=.98){
   noAvoid=true;try{
    let lastXRight=-Infinity;
    const hasBottomYTick=yt.some(v=>Math.abs(Y(v)-y1)<16);
    for(const v of xt){
     const tx=X(v),lbl=fmt(v);
     hairline(c,tx,y1,tx,y1+6);
     c.save();c.font=`300 18px ${FONTS.mono}`;const tw=c.measureText(lbl).width;c.restore();
     const nearCorner=hasBottomYTick&&(tx-tw/2<x0-4);
     const drawX=nearCorner?x0+2:tx,align=nearCorner?"left":"center";
     const leftEdge=nearCorner?drawX:tx-tw/2,rightEdge=nearCorner?drawX+tw:tx+tw/2;
     if(leftEdge<lastXRight+8)continue;
     text(c,lbl,drawX,y1+22,18,p.muted,align,"mono");labels[labels.length-1].role="tick";
     lastXRight=rightEdge;
    }
   }finally{noAvoid=false;}
   noAvoid=true;try{
    let lastYBot=Infinity,lastYTop=-Infinity;
    for(const v of yt){
     const ty=Y(v),lbl=fmt(v);
     hairline(c,x0-6,ty,x0,ty);
     if(Math.abs(ty-lastYBot)<22||Math.abs(ty-lastYTop)<22)continue;
     text(c,lbl,x0-12,ty,18,p.muted,"right","mono");labels[labels.length-1].role="tick";
     lastYBot=ty;lastYTop=ty;
    }
   }finally{noAvoid=false;}
   if(o.xLabel){text(c,String(o.xLabel),x1,y1+(xt.length?50:24),18,p.muted,"right","sans");}
   if(o.yLabel){text(c,String(o.yLabel),x0,y0-22,18,p.muted,"left","sans");}
  }
  stageBoxes.push({kind:"diagram",id:"axes_"+(++cardSeq),label:"A.axes",box:deviceBox(c,box[0],box[1],box[2],box[3]),alpha:c.globalAlpha});
  return {X,Y,box,x:xr,y:yr,_xTicksCount:xt.length};}
 // A.bars(ctx, axesOrBox, [{label, value, color}], {max, progress, unit, width, values, stagger})
 // Category bars on one shared scale; values shown above the bars; returns bar boxes.
 function bars(c,ax,data,o={}){
  if(Array.isArray(ax)&&ax.length===4&&(ax[2]<ax[0]||(ax[3]<ax[1]&&ax[3]<130))){
   throw Error(`A.bars box [${ax.join(",")}] must be corners [x0, y0, x1, y1] with x0 < x1 and y0 < y1 — NOT [x, y, width, height]!`);
  }
  if(ax&&ax.X&&ax._xTicksCount>0&&Array.isArray(data)&&data.some(d=>d&&d.label)){
   throw Error("A.bars with labeled categories collides with A.axes numeric xTicks — pass { xTicks: 0 } to A.axes(...), or pass a plain [x0, y0, x1, y1] box directly to A.bars(...)");
  }
  const vals=data.map(d=>d.value);
  const p=standard.palette,box=normBox(ax.box||ax),[x0,y0,x1,y1]=box,n=data.length;
  const max=o.max??(ax.y?ax.y[1]:Math.max(0,...vals)*1.15||1);
  const min=ax.y?ax.y[0]:Math.min(0,...vals)*(Math.min(0,...vals)<0?1.15:1);
  const baseVal=min<0&&max>=0?0:min;
  const toY=v=>y1-(v-min)/(max-min||1)*(y1-y0);
  const baseY=toY(baseVal);
  const slot=(x1-x0)/n,bw=slot*(o.width??.5),out=[];
  if(!ax.X){line(c,x0,baseY,x1,baseY,p.ink,1.5);}
  else if(min<0&&max>0){line(c,x0,baseY,x1,baseY,p.muted,1.2,0.7);}
  data.forEach((d,i)=>{const q=o.progress==null?1:clamp((o.progress*(n+(o.stagger??.6)*(n-1))-i*(o.stagger??.6)));const e=ease(q);
   const cx=x0+slot*(i+.5),valY=lerp(baseY,toY(d.value),e),bx=cx-bw/2,by=Math.min(baseY,valY),bh=Math.abs(baseY-valY);
   c.save();rr(c,bx,by,bw,bh,3);c.fillStyle=col(d.color||"blue");c.globalAlpha*=.88;c.fill();c.restore();
   if(bh>0){c.save();c.fillStyle=col(d.color||"blue");c.fillRect(bx,d.value>=baseVal?by:by+bh-2,bw,2);c.restore();}
   // 默认最多一位小数：柱在做增长动画时 value 是插值中间值，String() 会把 8.885422338 印在柱顶
   // （11-11 制造业那门实拍）。定性对比请直接传 {values:false}。
   const num=o.format?o.format(d.value):(Math.abs(d.value-Math.round(d.value))<1e-9?String(Math.round(d.value)):d.value.toFixed(1));
   if(o.values!==false&&q>=.98)text(c,num+(o.unit||""),cx,d.value>=baseVal?by-20:by+bh+20,o.valueSize||26,col(d.color||"ink"),"center","mono");
   if(d.label&&!ax.X)text(c,String(d.label),cx,y1+24,18,p.muted,"center","sans");
   else if(d.label){text(c,String(d.label),cx,y1+24,18,p.muted,"center","sans");}
   out.push(boxOf(bx,by,bw,bh));});
  if(!ax.X){stageBoxes.push({kind:"diagram",id:"bars_"+(++cardSeq),label:"A.bars",box:deviceBox(c,box[0],box[1],box[2],box[3]),alpha:c.globalAlpha});}
  return out;}
 // A.plot(ctx, axes, points [[x,y],...] or f(x), {color, width, progress, samples, fill, dash}) → {end}.
 function plot(c,ax,data,o={}){
  if(!ax||typeof ax.X!=="function"||typeof ax.Y!=="function"||!Array.isArray(ax.x)){
   throw Error("A.plot(ctx, ax, data) needs the axes object returned by const ax = A.axes(ctx, [x0, y0, x1, y1], {x:[...], y:[...]}) (note y0 < y1), not a raw array");
  }
  let pts=data;if(typeof data==="function"){const n=o.samples||120,[a,b]=o.domain||ax.x;pts=Array.from({length:n+1},(_,i)=>{const v=a+(b-a)*i/n;return [v,data(v)];});}
  const P=pts.map(([u,v])=>[ax.X(u),ax.Y(v)]);
  if(o.fill&&(o.progress??1)>=1)clipTo(c,normBox(ax.box||[0,0,W,H]),()=>{c.save();c.beginPath();c.moveTo(P[0][0],ax.Y(ax.y[0]));P.forEach(q=>c.lineTo(q[0],q[1]));c.lineTo(P[P.length-1][0],ax.Y(ax.y[0]));c.closePath();c.fillStyle=tint(col(o.fill),.12);c.fill();c.restore();});
  const fit=P.filter(q=>Number.isFinite(q[1]));
  return clipTo(c,normBox(ax.box||[0,0,W,H]),()=>path(c,fit,{color:o.color||"blue",width:o.width??3,progress:o.progress??1,dash:o.dash}));}

 // ---- Timeline -------------------------------------------------------------------
 // A.timeline(ctx, x0, x1, y, events [{at, label, sub, color}], {range:[a,b], progress, ticks, format, side})
 // Events alternate above/below unless side is set; event years/values come from your facts. Returns event points.
 function timeline(c,x0,x1,y,events,o={}){
  const evs=(events||[]).map((e,i)=>{
   const rawAt=e&&(e.at??e.t??e.year??e.x);
   const hasAt=rawAt!=null&&rawAt!==""&&Number.isFinite(Number(rawAt));
   return {...e,at:hasAt?Number(rawAt):i,_hasAt:hasAt};
  });
  const p=standard.palette,r=o.range||[Math.min(...evs.map(e=>e.at)),Math.max(...evs.map(e=>e.at))],q=clamp(o.progress??1),fmt=o.format||(v=>String(v));
  const X=v=>x0+(v-r[0])/(r[1]-r[0]||1)*(x1-x0),xe=lerp(x0,x1,q);
  line(c,x0,y,xe,y,p.ink,2);
  if(q<1)dot(c,xe,y,3,p.ink);
  for(const v of o.ticks||[]){if(X(v)>xe)continue;hairline(c,X(v),y-5,X(v),y+5);}
  const out=[];
  evs.forEach((e,i)=>{const ex=X(e.at);out.push([ex,y]);if(ex>xe+.5)return;const up=o.side?o.side==="above":i%2===0,colr=col(e.color||"ink");
   c.beginPath();c.arc(ex,y,7,0,TAU);c.fillStyle=p.paper;c.fill();c.strokeStyle=colr;c.lineWidth=2.5;c.stroke();dot(c,ex,y,3,colr);
   const showAt=e._hasAt||typeof o.format==="function";
   hairline(c,ex,up?y-10:y+10,ex,up?(showAt?y-34:y-24):(showAt?y+34:y+24));
   if(showAt){
    // Read outward from the line: value, name, note (above the line the order is mirrored so the name stays on top).
    noAvoid=true;try{text(c,fmt(e.at),ex,up?y-48:y+48,20,colr,"center","mono");labels[labels.length-1].role="tick";}finally{noAvoid=false;}
    if(e.label)text(c,String(e.label),ex,up?(e.sub?y-108:y-80):y+80,22,p.ink,"center","sans");
    if(e.sub)text(c,String(e.sub),ex,up?y-80:y+108,18,p.muted,"center","sans");
   }else{
    noAvoid=true;
    try{
     if(e.label)text(c,String(e.label),ex,up?(e.sub?y-66:y-40):y+40,22,p.ink,"center","sans");
     if(e.sub)text(c,String(e.sub),ex,up?y-40:y+66,18,p.muted,"center","sans");
    }finally{noAvoid=false;}
   }
  });
  stageBoxes.push({
   kind:"timeline",
   id:"timeline_"+(++cardSeq),
   label:"timeline",
   box:deviceBox(c,Math.min(x0,x1),y-56,Math.max(x0,x1),y+56),
   alpha:c.globalAlpha,
  });
  return out;}

 // ---- Magnifier inset -----------------------------------------------------------
 // A.magnifier(ctx, [fx,fy], r, [lx,ly], R, drawFn, {color, alpha}): a lens at (lx,ly) radius R showing the area of
 // radius r around (fx,fy), redrawn by drawFn(ctx) at R/r scale (call your own drawing code in drawFn).
 function magnifier(c,f,r,l,R,drawFn,o={}){
  const p=standard.palette,s=R/r,colr=col(o.color||"ink"),a=o.alpha??1;
  c.save();c.globalAlpha*=a;
  c.beginPath();c.arc(f[0],f[1],r,0,TAU);c.strokeStyle=tint(colr,.7);c.lineWidth=1.25;c.setLineDash([4,4]);c.stroke();c.setLineDash([]);
  const d=Math.hypot(l[0]-f[0],l[1]-f[1])||1,ux=(l[0]-f[0])/d,uy=(l[1]-f[1])/d,nx=-uy,ny=ux;
  for(const sgn of [1,-1]){hairline(c,f[0]+nx*r*sgn,f[1]+ny*r*sgn,l[0]+nx*R*sgn,l[1]+ny*R*sgn,.9*a);}
  c.beginPath();c.arc(l[0],l[1],R,0,TAU);c.fillStyle=p.paper;c.fill();
  c.save();c.beginPath();c.arc(l[0],l[1],R,0,TAU);c.clip();c.translate(l[0],l[1]);c.scale(s,s);c.translate(-f[0],-f[1]);drawFn(c);c.restore();
  c.beginPath();c.arc(l[0],l[1],R,0,TAU);c.strokeStyle=colr;c.lineWidth=2.5;c.stroke();
  if(measuringStageFit){
   const tr=c.getTransform(),pts=[[l[0]-R,l[1]-R],[l[0]+R,l[1]+R]].map(([px,py])=>new DOMPoint(px,py).matrixTransform(tr));
   stageMeasureBoxes.push([Math.min(pts[0].x,pts[1].x),Math.min(pts[0].y,pts[1].y),Math.max(pts[0].x,pts[1].x),Math.max(pts[0].y,pts[1].y)]);
  }
  c.restore();return {lens:[l[0]-R,l[1]-R,l[0]+R,l[1]+R],scale:s};}

 // ---- Camera ------------------------------------------------------------------------
 // A.camera(ctx, t, [[time, {x, y, zoom}], ...]): push in / pan towards (x, y) at zoom; eased between keys.
 // Call inside ctx.save() before drawing the scene (after A.backdrop and A.heading), ctx.restore() after.
 function camera(c,t,keys){
  stageUsedCamera=true;
  if(!keys||!keys.length)return {zoom:1,x:640,y:338};
  const base=[[0,{x:640,y:338,zoom:1}]],K=keys[0][0]>0?base.concat(keys):keys;let a=K[0],b=K[K.length-1];
  for(let i=0;i<K.length-1;i++){if(t>=K[i][0]&&t<=K[i+1][0]){a=K[i];b=K[i+1];break;}}
  const q=t<=a[0]?0:t>=b[0]?1:ease((t-a[0])/Math.max(.001,b[0]-a[0]));
  const A0={x:640,y:338,zoom:1,...a[1]},B0={x:640,y:338,zoom:1,...b[1]},z=lerp(A0.zoom,B0.zoom,q),x=lerp(A0.x,B0.x,q),y=lerp(A0.y,B0.y,q);
  c.translate(640,338);c.scale(z,z);c.translate(-x,-y);return {zoom:z,x,y};}

 // ---- Layout archetypes -------------------------------------------------------------
 // A.layout(name, {n, ...}) → regions sized to fill the frame below the title (y 140–548). Pick one per shot in the storyboard.
 const LAYOUTS=["hero","hero-wide","compare","timeline","inset","quadrant","cycle","flow"];
 function layoutOf(name,o={}){
  const T=140,B=548,Lx=80,Rx=1200,Wd=Rx-Lx,Ht=B-T;
  if(name==="hero")return {name,stage:[Lx,T,Lx+Wd*.62,B],side:[Lx+Wd*.62+40,T,Rx,B],divider:Lx+Wd*.62+20};
  if(name==="hero-wide")return {name,stage:[Lx,T,Rx,B-64],strip:[Lx,B-52,Rx,B]};
  if(name==="compare"){const n=Math.max(2,Math.min(4,o.n||2)),g=40,w=(Wd-g*(n-1))/n;return {name,panels:Array.from({length:n},(_,i)=>[Lx+i*(w+g),T+36,Lx+i*(w+g)+w,B]),titles:Array.from({length:n},(_,i)=>[Lx+i*(w+g)+w/2,T+12]),baseline:B-40,scale:"same scale in every panel"};}
  if(name==="timeline"){const y=T+Ht*.5;return {name,line:[Lx+40,Rx-40,y],above:[Lx,T,Rx,y-20],below:[Lx,y+20,Rx,B]};}
  if(name==="inset"){const R=Math.min(170,o.r||170);return {name,main:[Lx,T,Lx+Wd*.6,B],lens:{x:Rx-R-20,y:T+Ht/2,r:R},note:[Lx+Wd*.6+20,B-60,Rx,B]};}
  if(name==="quadrant"){const cx=Lx+Wd/2,cy=T+Ht/2;return {name,center:[cx,cy],cells:[[Lx,T,cx-10,cy-10],[cx+10,T,Rx,cy-10],[Lx,cy+10,cx-10,B],[cx+10,cy+10,Rx,B]],xAxis:[Lx,cy,Rx,cy],yAxis:[cx,T,cx,B]};}
  if(name==="cycle"){const n=Math.max(3,o.n||4),cx=o.cx??(Lx+Wd*.4),cy=T+Ht/2,r=o.r??Ht*.36;return {name,center:[cx,cy],r,points:Array.from({length:n},(_,i)=>{const a=-Math.PI/2+i*TAU/n;return [cx+Math.cos(a)*r,cy+Math.sin(a)*r];}),side:[Lx+Wd*.78,T,Rx,B]};}
  if(name==="flow"){const n=Math.max(2,o.n||3),g=o.gap??56,w=(Wd-g*(n-1))/n,h=o.h??Math.min(150,Ht*.4),y=T+(Ht-h)/2;return {name,boxes:Array.from({length:n},(_,i)=>[Lx+i*(w+g),y,Lx+i*(w+g)+w,y+h]),y:y+h/2};}
  checks.push({kind:"unknown_layout",name:String(name)});return {name,stage:[Lx,T,Rx,B]};}
 // A.layout(...) result that names the missing field instead of returning undefined (v4 audit T4: L.side on a layout without
 // a side column was the most common cause of NaN positions and stuck shots).
 // Region boxes [x0,y0,x1,y1] also read as .x0 .y0 .x1 .y1 .cx .cy .w .h (authors wrote side.cx and got undefined).
 function regionBox(b){if(!Array.isArray(b)||b.length!==4||!b.every(v=>typeof v==="number"))return Array.isArray(b)?b.map(regionBox):b;
  const q=b.slice(),g={x0:()=>q[0],y0:()=>q[1],x1:()=>q[2],y1:()=>q[3],cx:()=>(q[0]+q[2])/2,cy:()=>(q[1]+q[3])/2,w:()=>q[2]-q[0],h:()=>q[3]-q[1],
   left:()=>q[0],top:()=>q[1],right:()=>q[2],bottom:()=>q[3],width:()=>q[2]-q[0],height:()=>q[3]-q[1]};   // the names authors reach for (maths batch 11-07: panel.bottom)
  for(const [k,f] of Object.entries(g))Object.defineProperty(q,k,{get:f});return q;}
 // A layout array that is not a box ([x0, x1, y] of timeline.line, [x, y] points) also reads by name; a name it does not have
// throws with the field list (bench kakeya v6 11-06: line.x0 / line.y were undefined, every render crashed on NaN).
function namedArray(a,names,where){if(!Array.isArray(a)||a.length!==names.length||!a.every(v=>typeof v==="number"))return a;
  const q=a.slice();names.forEach((n,i)=>Object.defineProperty(q,n,{get(){return q[i];}}));
  return new Proxy(q,{get(t,k,recv){if(typeof k!=="string"||k in t||/^\d+$/.test(k)||k==="then"||k==="toJSON")return Reflect.get(t,k,recv);
   throw new Error(`${where} is [${names.join(", ")}]; it has no field "${k}" (read ${names.map((n,i)=>where.split(".").pop()+"["+i+"] or ."+n).join(", ")})`);}});}
function strictLayout(name,o){const r=layoutOf(name,o);for(const k of Object.keys(r))r[k]=regionBox(r[k]);
  if(name==="timeline")r.line=namedArray(r.line,["x0","x1","y"],'A.layout("timeline").line');
  for(const k of ["center","titles"])if(Array.isArray(r[k])&&r[k].length===2&&typeof r[k][0]==="number")r[k]=namedArray(r[k],["x","y"],`A.layout("${name}").${k}`);
  return new Proxy(r,{get(t,k,recv){if(typeof k!=="string"||k in t||k==="then"||k==="toJSON")return Reflect.get(t,k,recv);
   throw new Error(`A.layout("${t.name}") has no field "${k}"; its fields are: ${Object.keys(t).join(", ")}`);}});}

// ---- v3.1: fit-to-region, own-ink subjects, graphics ink map, geometry --------------------------
 // Components that take {fit: [x0,y0,x1,y1]} are scaled and centred to fill that region (8% margin):
 // drawn once invisibly at unit size, measured, then drawn for real. Labels/checks of the dry run are discarded.
 // A point as an [x, y] array that can also be read as p.x / p.y (agents use both).
 function xy(p){const q=[p[0],p[1]];Object.defineProperty(q,'x',{get(){return q[0];}});Object.defineProperty(q,'y',{get(){return q[1];}});return q;}
 function fitInto(c,region,natural,draw){
  const m=.08,rw=(region[2]-region[0])*(1-2*m),rh=(region[3]-region[1])*(1-2*m),nl=labels.length,nc=checks.length,sup=suppressText;let b;
  c.save();c.globalAlpha=0;suppressText=true;try{b=quiet(natural);}finally{suppressText=sup;c.restore();}
  labels.length=nl;checks.length=nc;
  const bw=Math.max(1,b[2]-b[0]),bh=Math.max(1,b[3]-b[1]),k=Math.min(rw/bw,rh/bh),cx=(region[0]+region[2])/2,cy=(region[1]+region[3])/2;
  return draw(k,cx-(b[0]+b[2])/2*k,cy-(b[1]+b[3])/2*k);}
 let plainBackdrop=false;
 // Graphics-only ink map of the frame at t: flat paper, no text, no subtitles; 8 px cells, "1" = drawn.
 function inkMap(t){
  plainBackdrop=true;suppressText=true;
  try{drawAt(t,false);}finally{plainBackdrop=false;suppressText=false;}
  const d=ctx.getImageData(0,0,W,H).data,[pr,pg,pb]=rgb(standard.palette.paper),C=8,cols=Math.floor(W/C),rows=Math.floor(H/C);let bits="",edges="";
  const diff=(i,j)=>Math.abs(d[i]-d[j])+Math.abs(d[i+1]-d[j+1])+Math.abs(d[i+2]-d[j+2]);
  // bits: anything drawn (fills included); edges: actual detail (lines, outlines, shapes), so a flat tinted box is not "content".
  for(let r=0;r<rows;r++)for(let q=0;q<cols;q++){let n=0,e=0;
   for(let y=r*C;y<r*C+C;y+=2)for(let x=q*C;x<q*C+C;x+=2){const i=(y*W+x)*4;if(Math.abs(d[i]-pr)+Math.abs(d[i+1]-pg)+Math.abs(d[i+2]-pb)>42)n++;
    if(x+2<W&&y+2<H&&(diff(i,i+8)>60||diff(i,i+W*8)>60))e++;}
   bits+=n>=2?"1":"0";edges+=e>=1?"1":"0";}
  return {cell:C,cols,rows,bits,edges};}

 // ---- Geometry ---------------------------------------------------------------------------------
 // A.plane(ctx, [x0,y0,x1,y1], {range:[xmin,xmax,ymin,ymax], matrix:[[a,b],[c,d]], progress, grid, axes, ghost, color})
 // A coordinate plane filling the box; the whole grid is transformed by matrix (progress 0..1 animates identity → matrix).
 // Returns {P(x,y) → canvas point after the transform, R(x,y) → before it, u (px per unit), origin, matrix, det, box}.
 // Drawing in plane / axes coordinates stays inside that coordinate window (11-08, admin; maths batch: a Taylor polynomial
 // drawn with ctx.lineTo through pl.P left the plane upward and entered the title band in 77 of 115 renders). A small margin
 // keeps arrow heads and dots on the window edge whole.
 function clipTo(c,box,fn,m=6){c.save();c.beginPath();c.rect(box[0]-m,box[1]-m,box[2]-box[0]+2*m,box[3]-box[1]+2*m);c.clip();
  try{return fn();}finally{c.restore();}}
 function plane(c,box,o={}){
  box=normBox(box);
  const p=standard.palette,r=o.range||[-1,4,-1,3],q=clamp(o.progress??1),M0=o.matrix||[[1,0],[0,1]];
  const M=[[lerp(1,M0[0][0],q),lerp(0,M0[0][1],q)],[lerp(0,M0[1][0],q),lerp(1,M0[1][1],q)]];
  const u=Math.min((box[2]-box[0])/(r[1]-r[0]),(box[3]-box[1])/(r[3]-r[2]));
  const ox=box[0]+((box[2]-box[0])-(r[1]-r[0])*u)/2-r[0]*u,oy=box[3]-((box[3]-box[1])-(r[3]-r[2])*u)/2+r[2]*u;
  const P=(x,y)=>[ox+(M[0][0]*x+M[0][1]*y)*u,oy-(M[1][0]*x+M[1][1]*y)*u],R=(x,y)=>[ox+x*u,oy-y*u];
  const ident=M0[0][0]===1&&M0[0][1]===0&&M0[1][0]===0&&M0[1][1]===1,span=Math.ceil(Math.max(r[1]-r[0],r[3]-r[2])*2.2);
  const lines=(F,color,w)=>{for(let i=-span;i<=span;i++){for(const [a,b] of [[F(i,-span),F(i,span)],[F(-span,i),F(span,i)]]){
     c.beginPath();c.moveTo(a[0],a[1]);c.lineTo(b[0],b[1]);c.strokeStyle=color;c.lineWidth=w;c.stroke();}}};
  c.save();c.beginPath();c.rect(box[0],box[1],box[2]-box[0],box[3]-box[1]);c.clip();
  if(!ident&&q>0&&o.ghost!==false)lines(R,tint("ink",.06),1);
  if(o.grid!==false)lines(P,tint(o.color||"ink",.17),1.2);
  if(o.axes!==false){for(const [a,b] of [[P(-span,0),P(span,0)],[P(0,-span),P(0,span)]]){c.beginPath();c.moveTo(a[0],a[1]);c.lineTo(b[0],b[1]);c.strokeStyle=tint("ink",.55);c.lineWidth=1.8;c.stroke();}}
  c.restore();
  if(measuringStageFit){
   const tr=c.getTransform(),pts=[[box[0],box[1]],[box[2],box[3]]].map(([px,py])=>new DOMPoint(px,py).matrixTransform(tr));
   stageMeasureBoxes.push([Math.min(pts[0].x,pts[1].x),Math.min(pts[0].y,pts[1].y),Math.max(pts[0].x,pts[1].x),Math.max(pts[0].y,pts[1].y)]);
  }
  const out={P,R,u,origin:[ox,oy],matrix:M,det:M[0][0]*M[1][1]-M[0][1]*M[1][0],box,range:r};
  // pl.clip(() => {...}): anything drawn inside stays inside the plane window (own ctx.lineTo curves included).
  out.clip=fn=>clipTo(c,box,fn);
  // pl.curve(f, {from, to, color, width, progress, dash, samples}): the graph y = f(x) in plane coordinates, clipped to the
  // window; points where f is not finite break the curve instead of crashing.
  out.curve=(f,q={})=>clipTo(c,box,()=>{const a=q.from??r[0],b=q.to??r[1],n=q.samples||160,pr=clamp(q.progress??1),end=a+(b-a)*pr;
   c.save();c.strokeStyle=col(q.color||"blue");c.lineWidth=q.width??3;c.lineJoin="round";c.lineCap="round";if(q.dash)c.setLineDash(q.dash);
   c.beginPath();let pen=false;const pts=[];
   for(let i=0;i<=n;i++){const x=a+(end-a)*i/n,y=f(x);if(!Number.isFinite(y)||Math.abs(y)>1e6){pen=false;continue;}
    const [X,Y]=P(x,y);if(pen)c.lineTo(X,Y);else c.moveTo(X,Y);pen=true;pts.push([X,Y]);}
   c.stroke();c.restore();return {points:pts};});
  return out;}
 // A.vector(ctx, from, to, {color, width, label, side, progress, plane}): an arrow; with plane, from/to are plane coordinates.
 function vector(c,from,to,o={}){const pl=o.plane,a=pl?pl.P(from[0],from[1]):from,b=pl?pl.P(to[0],to[1]):to;
  const draw_=()=>arrow(c,a[0],a[1],b[0],b[1],{color:o.color||"blue",width:o.width??3.5,progress:o.progress});pl&&pl.box?clipTo(c,pl.box,draw_):draw_();
  if(o.label&&(o.progress??1)>.85)label(c,o.label,b[0],b[1],{side:o.side||(b[0]>=a[0]?"right":"left"),color:col(o.color||"blue"),size:o.size||24});
  return {from:a,to:b};}
 // A.polygon(ctx, points, {color, fill (opacity, 0 for none), width, dash, labels, plane, progress}): outline + tint fill.
 // Returns {points (canvas), center, area (in plane units when plane is given, else px²)}.
 function polygon(c,pts,o={}){const pl=o.plane,P=pts.map(q=>pl?pl.P(q[0],q[1]):q),color=o.color||"blue";
  let area=0;for(let i=0;i<pts.length;i++){const a=pts[i],b=pts[(i+1)%pts.length];area+=a[0]*b[1]-b[0]*a[1];}area=Math.abs(area)/2;
  const cx=P.reduce((s,q)=>s+q[0],0)/P.length,cy=P.reduce((s,q)=>s+q[1],0)/P.length;
  const shape=()=>{c.save();c.globalAlpha*=clamp(o.progress??1);c.beginPath();c.moveTo(P[0][0],P[0][1]);for(const q of P.slice(1))c.lineTo(q[0],q[1]);c.closePath();
  if((o.fill??.16)>0){c.fillStyle=tint(color,o.fill??.16);c.fill();}
  c.strokeStyle=col(color);c.lineWidth=o.width??2.5;c.lineJoin="round";if(o.dash)c.setLineDash(o.dash);c.stroke();c.restore();};pl&&pl.box?clipTo(c,pl.box,shape):shape();
  (o.labels||[]).forEach((t,i)=>{if(!t)return;const dx=P[i][0]-cx,dy=P[i][1]-cy;
   label(c,t,P[i][0],P[i][1],{side:Math.abs(dx)>Math.abs(dy)?(dx>0?"right":"left"):(dy>0?"below":"above"),color:col(color),size:o.size||22});});
  return {points:P,center:[cx,cy],area:pl?area:area};}
 // A.angle(ctx, vertex, a, b, {r, color, label, plane}): the arc of the smaller angle from ray vertex→a to vertex→b.
 function angle(c,v,a,b,o={}){const pl=o.plane,V=pl?pl.P(v[0],v[1]):v,PA=pl?pl.P(a[0],a[1]):a,PB=pl?pl.P(b[0],b[1]):b,r=o.r??46;
  let a1=Math.atan2(PA[1]-V[1],PA[0]-V[0]),a2=Math.atan2(PB[1]-V[1],PB[0]-V[0]),d=a2-a1;while(d>Math.PI)d-=TAU;while(d<-Math.PI)d+=TAU;
  c.save();c.beginPath();c.arc(V[0],V[1],r,a1,a1+d,d<0);c.strokeStyle=col(o.color||"ink");c.lineWidth=o.width??2;c.stroke();c.restore();
  const mid=a1+d/2;if(o.label)label(c,o.label,V[0]+Math.cos(mid)*(r+20),V[1]+Math.sin(mid)*(r+20),{side:Math.cos(mid)>=0?"right":"left",color:col(o.color||"ink"),size:o.size||22});
  return {vertex:V,radians:Math.abs(d)};}
 // A.brace(ctx, x0, y0, x1, y1, {label, color, depth, side}): a curly brace along the segment (bulging to its left, or right with side:"right").
 function brace(c,x0,y0,x1,y1,o={}){const L=Math.hypot(x1-x0,y1-y0)||1,ux=(x1-x0)/L,uy=(y1-y0)/L,s=o.side==="right"?1:-1,nx=-uy*s,ny=ux*s,d=o.depth??16;
  const at=(t,k)=>[x0+ux*L*t+nx*d*k,y0+uy*L*t+ny*d*k];
  c.save();c.beginPath();let q=at(0,0);c.moveTo(q[0],q[1]);
  const curve=(c1,c2,e)=>{const a=at(...c1),b=at(...c2),f=at(...e);c.bezierCurveTo(a[0],a[1],b[0],b[1],f[0],f[1]);};
  curve([0,.9],[.06,1],[.2,1]);curve([.38,1],[.47,1.1],[.5,2]);curve([.53,1.1],[.62,1],[.8,1]);curve([.94,1],[1,.9],[1,0]);
  c.strokeStyle=col(o.color||"ink");c.lineWidth=o.width??2;c.lineJoin="round";c.stroke();c.restore();
  const tip=at(.5,2);if(o.label)label(c,o.label,tip[0],tip[1],{side:Math.abs(nx)>Math.abs(ny)?(nx>0?"right":"left"):(ny>0?"below":"above"),color:col(o.color||"ink"),size:o.size||22});
  return {tip};}

 // A.ring(ctx, cx, cy, r, {id, color, width, dash, fill, from, to, progress, label, side, sector, radiusScale})
 // A circle, arc or sector drawn as one component; progress 0..1 draws it from `from` toward `to`. Returns {cx, cy, r, at(angle) → point}.
 function ring(c,cx,cy,r,o={}){if (activeGraphic) activeGraphic.isContainer = true;const color=o.color||"ink",a0=o.from??-Math.PI/2,a1=o.to??(a0+TAU),q=clamp(o.progress??1),end=a0+(a1-a0)*q;
  const radiusRef=numericModels.resolve(r)?r:null;
  if(radiusRef||o.id!==undefined)geometryId(o.id);
  if(radiusRef)r=modelScalar(r,undefined,"A.ring radius");
  const radiusScale = o.radiusScale ?? 1;
  if (!Number.isFinite(radiusScale) || radiusScale <= 0) {
   throw Error("A.ring radiusScale needs a positive finite pixels-per-unit scale");
  }
  r *= radiusScale;
  if (activeGraphic && !o.sector) {
   const rtr = c.getTransform(), rsx = Math.hypot(rtr.a, rtr.b), rsy = Math.hypot(rtr.c, rtr.d);
   if (rsx > 0 && Math.abs(rsx - rsy) <= 1e-4 * Math.max(1, rsx, rsy)) {
    const [dcx, dcy] = devicePoint(c, [cx, cy]);
    (activeGraphic.rings ||= []).push([dcx, dcy, r * rsx]);
   }
  }
  c.save();c.beginPath();if(o.sector)c.moveTo(cx,cy);c.arc(cx,cy,r,a0,end,a1<a0);if(o.sector)c.closePath();
  if(o.fill){c.fillStyle=tint(color,o.fill);c.fill();}
  c.strokeStyle=col(color);c.lineWidth=o.width??2.5;if(o.dash)c.setLineDash(o.dash);c.lineCap="round";c.stroke();
  if(o.id!==undefined){
   const tr=c.getTransform(),sx=Math.hypot(tr.a,tr.b),sy=Math.hypot(tr.c,tr.d);
   const circular=sx>0&&sy>0&&Math.abs(sx-sy)<=1e-8*Math.max(sx,sy)&&Math.abs(tr.a*tr.c+tr.b*tr.d)<=1e-8*sx*sy;
   const orient=tr.a*tr.d-tr.b*tr.c<0?-1:1;
   const sweep=orient*Math.sign(end-a0)*Math.min(TAU,Math.abs(end-a0));
   const stroke=parseColor(c.strokeStyle);
   const alpha=sweep&&r>0?(stroke?.[3]??0)*c.globalAlpha:0;
   geometry[o.id]={type:circular?"arc":"ellipse",center:devicePoint(c,[cx,cy]),radius:r*sx,stroke_width_px:c.lineWidth*sx,
    start:Math.atan2(tr.b,tr.a)+orient*a0,sweep,alpha,
    clipped:clipActive,solid:c.getLineDash().length===0&&c.globalCompositeOperation==="source-over"};
   if(radiusRef)bindModel(o.id,radiusRef,alpha,"arc");
  }
  c.restore();
  const at=t=>[cx+Math.cos(t)*r,cy+Math.sin(t)*r];
  if(o.label&&q>.85){const m=(a0+end)/2,pt=at(m);label(c,o.label,pt[0],pt[1],{side:o.side||(Math.cos(m)>=0?"right":"left"),color:col(color),size:o.size||22});}
  return {cx,cy,r,at};}
 // A.segment(ctx, a, b, {color, width, dash, plane, progress, label, side, ends: true}): a line segment (a needle, a side, a bar);
 // with plane, a/b are plane coordinates; ends draws small round caps. Returns {a, b, mid}.
 function segment(c,a,b,o={}){const pl=o.plane,A0=pl?pl.P(a[0],a[1]):a,B0=pl?pl.P(b[0],b[1]):b,q=clamp(o.progress??1);
  if(o.id!==undefined)geometryId(o.id);
  let fraction=q,bound=false;
  if(Object.hasOwn(o,'value')){
   if(o.id===undefined)geometryId(o.id);
   const scalar=modelScalar(o.value,o.component,"A.segment"),domain=o.domain;
   if(!Array.isArray(domain)||domain.length!==2||!domain.every(Number.isFinite)||domain[1]<=domain[0]
       ||scalar<domain[0]||scalar>domain[1])throw Error(`A.segment ${o.id} value ${scalar} must lie inside a finite increasing domain [min,max]; no silent clamping`);
   if(!finitePoint(A0)||!finitePoint(B0)||Math.hypot(B0[0]-A0[0],B0[1]-A0[1])<=0||!Number.isFinite(o.width??3)||(o.width??3)<=0)
    throw Error("A.segment bound value needs distinct finite endpoints and positive width");
   if(!Number.isFinite(o.progress??1)||(o.progress??1)<0||(o.progress??1)>1)throw Error("A.segment bound progress must be 0–1 visibility; animate the numeric value inside the model");
   fraction=(scalar-domain[0])/(domain[1]-domain[0]);bound=true;
  }
  const E=[lerp(A0[0],B0[0],fraction),lerp(A0[1],B0[1],fraction)];
  const ancestorClipped=clipActive;
  let anchorVisible=false;
  const seg=()=>{c.save();if(bound)c.globalAlpha*=q;c.beginPath();c.moveTo(A0[0],A0[1]);c.lineTo(E[0],E[1]);c.strokeStyle=col(o.color||"ink");c.lineWidth=o.width??3;c.lineCap="round";if(o.dash)c.setLineDash(o.dash);c.stroke();
  if(o.id!==undefined){
   const stroke=parseColor(c.strokeStyle);
   anchorVisible=!ancestorClipped&&(stroke?.[3]??0)*c.globalAlpha>=.95
    &&c.globalCompositeOperation==="source-over"&&c.getLineDash().length===0;
  }
  if(o.ends){for(const pt of [A0,E]){c.beginPath();c.arc(pt[0],pt[1],(o.width??3)*1.1+1.5,0,TAU);c.fillStyle=col(o.color||"ink");c.fill();}}c.restore();};pl&&pl.box?clipTo(c,pl.box,seg):seg();
  if(o.id!==undefined){
    const alpha=c.globalAlpha*(bound?q:1);
    const clipped=pl&&pl.box&&[A0,E].some(([x,y])=>x<pl.box[0]-6||x>pl.box[2]+6||y<pl.box[1]-6||y>pl.box[3]+6);
    const anchorClipped=pl&&pl.box&&[A0,E].some(([x,y])=>x<pl.box[0]||x>pl.box[2]||y<pl.box[1]||y>pl.box[3]);
    geometry[o.id]={type:"segment",points:[devicePoint(c,A0),devicePoint(c,E)],alpha,
      clipped:Boolean(clipped),anchor_visible:anchorVisible&&!anchorClipped};
    if(bound){
     bindModel(o.id,o.value,alpha,"segment",o.component);
     geometry[o.id].encoding={domain:o.domain.slice(),range:[devicePoint(c,A0),devicePoint(c,B0)],fraction};
    }
  }
  const mid=[(A0[0]+E[0])/2,(A0[1]+E[1])/2];if(o.label&&q>.85)label(c,o.label,mid[0],mid[1],{side:o.side||"above",color:col(o.color||"ink"),size:o.size||22});
  return {a:A0,b:E,mid};}
 // A.dimension(ctx, a, b, {id, label, offset, color}): a dimension line beside a→b.
 function dimension(c,a,b,o={}){
  if(o.id!==undefined)geometryId(o.id);
  const off=o.offset??28,L=Math.hypot(b[0]-a[0],b[1]-a[1])||1,nx=-(b[1]-a[1])/L*off,ny=(b[0]-a[0])/L*off,color=o.color||"muted";
  const A1=[a[0]+nx,a[1]+ny],B1=[b[0]+nx,b[1]+ny];
  c.save();c.strokeStyle=col(color);c.lineWidth=1.2;for(const [p0,p1] of [[a,A1],[b,B1]]){c.beginPath();c.moveTo(p0[0],p0[1]);c.lineTo(p1[0]+nx*.25,p1[1]+ny*.25);c.stroke();}c.restore();
  arrow(c,(A1[0]+B1[0])/2,(A1[1]+B1[1])/2,B1[0],B1[1],{color,width:1.6,head:8});arrow(c,(A1[0]+B1[0])/2,(A1[1]+B1[1])/2,A1[0],A1[1],{color,width:1.6,head:8});
  if(o.id!==undefined)geometry[o.id]={type:"dimension",points:[devicePoint(c,A1),devicePoint(c,B1)],alpha:c.globalAlpha};
  const mid=[(A1[0]+B1[0])/2,(A1[1]+B1[1])/2];if(o.label)label(c,o.label,mid[0],mid[1],{side:Math.abs(nx)>Math.abs(ny)?(nx>0?"right":"left"):(ny>0?"below":"above"),color:col(color),size:o.size||20});
  return {mid};}

 // Measured text owns a reserved rectangle. Do not shrink, clip or silently
 // drop overflow; a failed fit requires a larger region or fewer simultaneous
 // groups. The caller decides content and visual hierarchy.
 function textBlock(c,value,region,o={}){
  const b=Array.isArray(region)?region:[region.x0,region.y0,region.x1,region.y1];
  const size=o.size??24,lh=size*(o.lineHeight??1.45),pad=o.padding??0;
  if(b.length!==4||!b.every(Number.isFinite)||b[2]<=b[0]||b[3]<=b[1]||!Number.isFinite(size)||!Number.isFinite(lh)||!Number.isFinite(pad)||size<18||lh<size*1.2||pad<0)
   throw Error("textBlock: invalid region, size or line height");
  const width=b[2]-b[0]-2*pad,lines=[];
  c.save();c.font=`${size}px ${FONTS.sans}`;
  for(const paragraph of String(value).split("\n")){
   let line_="";
   for(const ch of Array.from(paragraph)){
    if(c.measureText(ch).width>width){c.restore();throw Error("textBlock: region too narrow for glyph; enlarge the region");}
    const next=line_+ch;
    if(c.measureText(next).width>width&&line_){lines.push(line_);line_=ch;}else line_=next;
   }
   lines.push(line_);
  }
  c.restore();
  const height=lines.length*lh;
  if(height>b[3]-b[1]-2*pad||(o.maxLines&&lines.length>o.maxLines))
   throw Error("textBlock: text does not fit reserved region; split the beat or enlarge the region, never shrink or truncate");
  const id=String(o.id??("block-"+b.join("-"))),x=b[0]+pad,y=b[1]+pad+size*.8;
  const priorAvoid=noAvoid;noAvoid=true;
  try{for(let i=0;i<lines.length;i++){
   if(!lines[i])continue;
   text(c,lines[i],x,y+i*lh,size,palColor(o.color??"ink"),"left","sans");
   labels[labels.length-1].block_id=id;
  }}finally{noAvoid=priorAvoid;}
  return {box:b.slice(),lines:lines.length,height,bottom:b[1]+pad+height,overflow:false};
 }
 // A numerical chart owns disjoint header, data and axis-caption regions.
 // The helper arranges labels, not data or scientific interpretation.
 function chartPanel(c,region,o={}){
  const b=normBox(region),[x0,y0,x1,y1]=b;
  if(x1-x0<280||y1-y0<240)throw Error("chartPanel: panel too small; show fewer charts at once");
  const id=String(o.id??("chart-"+b.join("-"))),color=o.color??"blue";
  textBlock(c,o.title??"",[x0+12,y0+8,x1-12,y0+46],{id:id+"-title",size:26,color:"ink",maxLines:1,lineHeight:1.25});
  if(o.value)textBlock(c,o.value,[x0+12,y0+50,x1-12,y0+84],{id:id+"-value",size:22,color,maxLines:1,lineHeight:1.25});
  const plotBox=[x0+68,y0+106,x1-20,y1-54];
  const ax=axes(c,plotBox,{x:o.x,y:o.y,xTicks:o.xTicks??[o.x[0],o.x[1]],yTicks:o.yTicks??[o.y[0],o.y[1]],
   grid:o.grid??true,progress:o.progress??1,format:o.format});
  if(o.data)plot(c,ax,o.data,{color,width:o.width??3,progress:o.progress??1,fill:o.fill??false});
  if(o.xLabel)textBlock(c,o.xLabel,[x0+68,y1-24,x1-20,y1],{id:id+"-unit",size:18,color:"muted",maxLines:1,lineHeight:1.25});
  return {...ax,titleBox:[x0+12,y0+8,x1-12,y0+46],panel:b.slice()};
 }
 // A bounded orthogonal route with up to two bends. If the layout has no
 // such corridor, fail visibly instead of drawing through a protected region.
 function clearRoute(start,end,obstacles=[],padding=12){
  const point=p=>Array.isArray(p)&&p.length===2&&p.every(Number.isFinite);
  if(!point(start)||!point(end)||!Number.isFinite(padding)||padding<0||obstacles.length>80)
   throw Error("routeLink: invalid endpoints/padding or more than 80 protected regions");
  const boxes=obstacles.map(b=>{
   if(!Array.isArray(b)||b.length!==4||!b.every(Number.isFinite))throw Error("routeLink: invalid protected box");
   return [Math.min(b[0],b[2])-padding,Math.min(b[1],b[3])-padding,Math.max(b[0],b[2])+padding,Math.max(b[1],b[3])+padding];
  });
  const inside=(p,b)=>p[0]>b[0]&&p[0]<b[2]&&p[1]>b[1]&&p[1]<b[3];
  for(const [name,p] of [["start",start],["end",end]]){
   const b=boxes.find(b=>inside(p,b));
   if(b){
    const ports=[[b[0]-1,p[1]],[b[2]+1,p[1]],[p[0],b[1]-1],[p[0],b[3]+1]]
     .filter(q=>q[0]>=64&&q[0]<=1216&&q[1]>=132&&q[1]<=544&&!boxes.some(r=>inside(q,r)));
    throw Error("routeLink: "+name+" "+JSON.stringify(p)+" inside padded protected box "+JSON.stringify(b)+
     "; safe external ports "+JSON.stringify(ports)+". Choose a semantically correct port outside padding, or rearrange the region; do not disable protection.");
   }
  }
  const blocked=(a,b,r)=>a[1]===b[1]
   ? a[1]>r[1]&&a[1]<r[3]&&Math.max(Math.min(a[0],b[0]),r[0])<Math.min(Math.max(a[0],b[0]),r[2])
   : a[0]>r[0]&&a[0]<r[2]&&Math.max(Math.min(a[1],b[1]),r[1])<Math.min(Math.max(a[1],b[1]),r[3]);
  const xs=[start[0],end[0],...boxes.flatMap(b=>[b[0],b[2]])],ys=[start[1],end[1],...boxes.flatMap(b=>[b[1],b[3]])];
  const candidates=[...xs.map(x=>[start,[x,start[1]],[x,end[1]],end]),...ys.map(y=>[start,[start[0],y],[end[0],y],end])];
  let best=null,cost=Infinity;
  for(const raw of candidates){
   const pts=raw.filter((p,i)=>!i||p[0]!==raw[i-1][0]||p[1]!==raw[i-1][1]);
   if(pts.some(p=>p[0]<64||p[0]>1216||p[1]<132||p[1]>544))continue;
   let length=0,ok=true;
   for(let i=1;i<pts.length;i++){
    if(boxes.some(r=>blocked(pts[i-1],pts[i],r))){ok=false;break;}
    length+=Math.abs(pts[i][0]-pts[i-1][0])+Math.abs(pts[i][1]-pts[i-1][1]);
   }
   const value=length+16*Math.max(0,pts.length-2);
   if(ok&&value<cost){best=pts;cost=value;}
  }
  if(!best)throw Error("routeLink: no clear corridor in stage; rearrange groups or remove a redundant connection");
  return best;
 }
 // clearRoute end
 function routeLink(c,start,end,o={}){
  const textBoxes=o.avoidLabels===false?[]:labels.filter(l=>l.role!=="caption"&&(l.alpha??1)>=.15&&l.bounds).map(l=>l.bounds);
  const points=clearRoute(start,end,[...(o.obstacles||[]),...textBoxes],o.padding??12);
  const color=o.color??"ink",width=o.width??2.5;
  for(let i=1;i<points.length;i++){
   const a=points[i-1],b=points[i];
   if(i===points.length-1&&o.head!==false)arrow(c,a[0],a[1],b[0],b[1],{color,width,head:o.headSize??8});
   else line(c,a[0],a[1],b[0],b[1],color,width);
  }
  return {points};
 }
 // Layout grid (x0,y0,x1,y1): heading band, a stage for the figure, a side column for formulas.
 const REGION={heading:[80,48,1200,120],stage:[80,132,700,548],side:[740,132,1200,548],full:[80,132,1200,548]};
 // A pure, frame-order-independent state model for stores, budgets and queues.
 // All consumers (glyph counts, labels and admission animation) read one result.
 function inventoryState(t,o={}){
  const finite=(v,name)=>{if(typeof v!=="number"||!Number.isFinite(v))throw Error("inventoryState: invalid "+name);return v;};
  finite(t,"time");const capacity=finite(o.capacity,"capacity"),initial=finite(o.initial??0,"initial");
  if(capacity<0||initial<0||initial>capacity)throw Error("inventoryState: initial must be inside capacity");
  const events=[],inFlight=[],requests=[],ids=new Set();let available=initial,overflow=0;
  for(const [i,r] of (o.refills||[]).entries()){
   const at=finite(r.at,"refill at"),duration=finite(r.duration??0,"refill duration"),amount=finite(r.amount,"refill amount");
   if(duration<0||amount<0)throw Error("inventoryState: negative refill");
   if(t>=at&&t<at+duration)inFlight.push({id:r.id??("refill-"+i),amount,progress:(t-at)/duration});
   events.push({at:at+duration,type:"refill",amount});
  }
  for(const [i,r] of (o.requests||[]).entries()){
   const id=r.id??("request-"+i),at=finite(r.at,"request at"),cost=finite(r.cost,"request cost"),policy=r.policy??"queue";
   if(ids.has(id)||cost<0||!["queue","reject"].includes(policy))throw Error("inventoryState: invalid request");ids.add(id);
   const request={id,at,cost,policy,status:"not_arrived",admittedAt:null};requests.push(request);events.push({at,type:"request",request});
  }
  const waiting=[];
  const admit=(r,at)=>{available-=r.cost;r.status="admitted";r.admittedAt=at;};
  // At an exact boundary, completed refills are usable before a new arrival.
  events.sort((a,b)=>a.at-b.at||(a.type===b.type?0:(a.type==="refill"?-1:1)));
  for(const event of events){
   if(event.at>t)break;
   if(event.type==="refill"){
    overflow+=Math.max(0,available+event.amount-capacity);available=Math.min(capacity,available+event.amount);
   }else{
    const r=event.request;
    if(!waiting.length&&available>=r.cost)admit(r,event.at);
    else if(r.policy==="reject")r.status="rejected";
    else{r.status="waiting";waiting.push(r);}
   }
   while(waiting.length&&available>=waiting[0].cost)admit(waiting.shift(),event.at);
  }
  return {available,capacity,inFlight,requests,overflow};
 }
 // Inventory state helper end
 // Named geometry is recorded by the same components that actually draw it.
 // Artist-returned booleans cannot overwrite this record.
 const numericModels=globalThis.DirectorDataModel;
 let geometry=Object.create(null),modelSnapshots=Object.create(null),modelBindings=Object.create(null);
 function registerModel(snapshot){const old=modelSnapshots[snapshot.id];
  if(old&&JSON.stringify(old)!==JSON.stringify(snapshot))throw Error(`model ${snapshot.id} changed within the same frame`);
  modelSnapshots[snapshot.id]=snapshot;}
 function model(id,definition){const result=numericModels.create(id,definition);registerModel(result.snapshot());return result;}
 function calculation(){if(!calculationFactory)throw Error("write_calculation first, then use A.calculation()");
  if(!frameCalculation){frameCalculation=calculationFactory(currentT,payload.shot.duration,Object.freeze({model,...numericModels.helpers}));
   if(!frameCalculation||typeof frameCalculation.ref!=="function"||typeof frameCalculation.snapshot!=="function")throw Error("buildModel must return A.model");
   registerModel(frameCalculation.snapshot());}return frameCalculation;}
 function modelScalar(reference,index,consumer){const ref=numericModels.resolve(reference);
  if(!ref)throw Error(`${consumer} needs an opaque M.ref(node), not an independently typed value`);
  let value=ref.value;
  if(index!==undefined){
   if(!Number.isInteger(index)||index<0||!Array.isArray(value)||index>=value.length)
    throw Error(`${consumer} node ${ref.node} needs a valid numeric vector component; scalar nodes omit component`);
   value=value[index];
  }
  if(typeof value!=="number"||!Number.isFinite(value))throw Error(`${consumer} node ${ref.node} has ${Array.isArray(value)?"vector/array":"non-scalar"} value; choose its intended numeric component explicitly or use the point/curve consumer, never invent an extra value`);
  return value;}
 function bindModel(id,reference,alpha,component,index){const ref=numericModels.resolve(reference);if(!ref)throw Error(`${id} needs an opaque A.model.ref, not an independently typed value`);
  if(Object.hasOwn(modelBindings,id))throw Error(`model-bound object ${id} was drawn twice`);
  const frames=agentFrames();registerModel(ref.snapshot);modelBindings[id]={model:ref.model,node:ref.node,value:ref.value,alpha,
   component,source_line:frames[0]?.line??null};
  if(index!==undefined){modelBindings[id].value=modelScalar(reference,index,component);modelBindings[id].source_component=index;
   modelBindings[id].source_shape=Array.isArray(ref.value)?`vector[${ref.value.length}]`:"scalar";}
  return modelBindings[id].value;}
 function geometryId(id){if(typeof id!=="string"||!/^[a-z][a-z0-9-]{0,47}$/.test(id))throw new Error("geometry needs a stable lowercase object ID");
  if(Object.hasOwn(geometry,id))throw new Error(`geometry object ID "${id}" was drawn twice in one frame`);}
 function finitePoint(p){return Array.isArray(p)&&p.length===2&&p.every(Number.isFinite);}
 function devicePoint(c,p){const q=new DOMPoint(p[0],p[1]).matrixTransform(c.getTransform());return [q.x,q.y];}
 function point(c,id,p,o={}){geometryId(id);const alpha=clamp(o.progress??1),bindingAlpha=c.globalAlpha*alpha;
  const ref=numericModels.resolve(p);
  if(ref){
   p=bindModel(id,p,bindingAlpha,"point");
  }else if(Array.isArray(p)&&p.length===2){
   const [xRef,yRef]=p.map(numericModels.resolve);
   if(xRef||yRef){
    if(!xRef||!yRef||xRef.model!==yRef.model)throw Error(`A.point(${id}) requires two scalar refs from the same model`);
    const value=p.map(reference=>modelScalar(reference,undefined,`A.point(${id}) coordinate`));
    registerModel(xRef.snapshot);registerModel(yRef.snapshot);
    modelBindings[id]={model:xRef.model,coordinate_nodes:[xRef.node,yRef.node],value,
     alpha:bindingAlpha,component:"point",source_line:agentFrames()[0]?.line??null};
    p=value;
   }
  }
  if(!finitePoint(p))throw new Error(`A.point(${id}) needs finite [x,y], a point model ref or two scalar coordinate refs`);
  const q=o.plane?o.plane.P(p[0],p[1]):p,r=o.radius??7,device=devicePoint(c,q);
  if(!finitePoint(q)||!Number.isFinite(r)||r<=0||!Number.isFinite(alpha))throw new Error(`A.point(${id}) needs a visible finite point, progress and positive radius`);
  const color=o.color||A.C.ink;
  c.save();c.fillStyle=palColor(color,'#fff');
  const fill=parseColor(c.fillStyle);
  const anchorVisible=!clipActive&&(fill?.[3]??0)*c.globalAlpha*alpha>=.95&&c.globalCompositeOperation==="source-over";
  c.restore();
  geometry[id]={type:"point",point:device,alpha:c.globalAlpha*alpha,anchor_visible:anchorVisible};
  dot(c,q[0],q[1],r,color,alpha);return {id,point:q,x:q[0],y:q[1]};}
 function region(c,id,vertices,o={}){geometryId(id);if(numericModels.resolve(vertices))vertices=bindModel(id,vertices,c.globalAlpha*clamp(o.progress??1),"region");
  if(!Array.isArray(vertices)||vertices.length<3||vertices.length>256||!vertices.every(finitePoint))throw new Error(`A.region(${id}) needs 3–256 finite vertices`);
  const pts=vertices.map(p=>o.plane?o.plane.P(p[0],p[1]):p),alpha=clamp(o.progress??1);
  if(!pts.every(finitePoint)||!Number.isFinite(alpha))throw new Error(`A.region(${id}) transformed vertices and progress must be finite`);
  if(!Number.isFinite(o.width??2)||!Number.isFinite(o.fill??.1)||(o.width??2)<=0)throw new Error(`A.region(${id}) needs a visible finite outline width`);
  geometry[id]={type:"region",vertices:pts.map(p=>devicePoint(c,p)),alpha:c.globalAlpha*alpha};
  polygon(c,pts,{color:o.color||"teal",fill:o.fill??.1,width:o.width??2,progress:alpha});return {id,vertices:pts};}
 function modelCurve(c,id,reference,o={}){geometryId(id);const alpha=clamp(o.progress??1),pts=bindModel(id,reference,c.globalAlpha*alpha,"curve");
  if(!Array.isArray(pts)||pts.length<2||pts.length>1024||!pts.every(finitePoint)||!Number.isFinite(alpha))throw Error("A.modelCurve needs 2–1024 finite model sample points");
  if(!Number.isFinite(o.width??3)||(o.width??3)<=0)throw Error("A.modelCurve needs a visible finite width");
  const P=pts.map(p=>o.plane?o.plane.P(p[0],p[1]):p);if(!P.every(finitePoint))throw Error("model curve transform must be finite");
  path(c,P,{id,color:o.color||"blue",width:o.width??3,dash:o.dash,alpha,progress:1});return {id,points:P};}
 function modelReadout(c,id,labelText,reference,x,y,o={}){geometryId(id);modelScalar(reference,o.component,"A.modelReadout");const alpha=clamp(o.progress??1),value=bindModel(id,reference,c.globalAlpha*alpha,"readout",o.component);
  if(typeof value!=="number"||!Number.isFinite(alpha)||!Number.isInteger(o.digits??2)||(o.digits??2)<0||(o.digits??2)>8)throw Error("A.modelReadout needs a scalar model ref and digits 0–8");
  geometry[id]={type:"readout",alpha:c.globalAlpha*alpha};c.save();c.globalAlpha*=alpha;
  readout(c,labelText,value.toFixed(o.digits??2),x,y,o.color||A.C.ink,o.align||"left");c.restore();return {id,value};}
 function formula(c,index,x,y,size,color,align) {
  const tex=payload.shot.board_formulas?.[index];
  if(!Number.isInteger(index)||typeof tex!=="string"||!tex.trim()) {
   throw Error("A.formula requires an existing zero-based storyboard formula index");
  }
  return math(c,tex,x,y,size,color,align);
 }
 function intersect(p1,p2,p3,p4){
  if(!Array.isArray(p1)||!Array.isArray(p2)||!Array.isArray(p3)||!Array.isArray(p4))return null;
  const [x1,y1]=p1,[x2,y2]=p2,[x3,y3]=p3,[x4,y4]=p4;
  const den=(x1-x2)*(y3-y4)-(y1-y2)*(x3-x4);
  if(!Number.isFinite(den)||Math.abs(den)<1e-9)return null;
  const a=x1*y2-y1*x2,b=x3*y4-y3*x4;
  const ix=(a*(x3-x4)-(x1-x2)*b)/den,iy=(a*(y3-y4)-(y1-y2)*b)/den;
  return Number.isFinite(ix)&&Number.isFinite(iy)?[ix,iy]:null;
 }
 function proj3d(p,o={}){
  o=o||{};
  const cx=Number.isFinite(o.cx)?o.cx:640,cy=Number.isFinite(o.cy)?o.cy:340;
  if(!Array.isArray(p)||p.length<3||!Number.isFinite(p[0])||!Number.isFinite(p[1])||!Number.isFinite(p[2]))return [cx,cy];
  const [x,y,z]=p,sc=Number.isFinite(o.scale)?o.scale:140;
  const yaw=Number.isFinite(o.yaw)?o.yaw:0.55,pitch=Number.isFinite(o.pitch)?o.pitch:0.42,fov=o.fov??7.0;
  const cyw=Math.cos(yaw),syw=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch);
  const x1=x*cyw+z*syw,z1=-x*syw+z*cyw;
  const y2=y*cp-z1*sp,z2=y*sp+z1*cp;
  const persp=Number.isFinite(fov)&&fov>0?fov/Math.max(1.2,fov-z2):1;
  return [cx+x1*sc*persp,cy-y2*sc*persp];
 }
 function boundsOf(pts){
  if(!Array.isArray(pts)||!pts.length)return null;
  let x0=Infinity,y0=Infinity,x1=-Infinity,y1=-Infinity;
  for(const p of pts){
   if(!Array.isArray(p)||p.length<2||!Number.isFinite(p[0])||!Number.isFinite(p[1]))continue;
   if(p[0]<x0)x0=p[0];if(p[1]<y0)y0=p[1];if(p[0]>x1)x1=p[0];if(p[1]>y1)y1=p[1];
  }
  return Number.isFinite(x0)?[x0,y0,x1,y1]:null;
 }
 function scene3d(c,o={}){
  o=o||{};
  const rawBox=Array.isArray(o.box)&&o.box.length===4?o.box:[90,148,1190,528];
  const bx0=clamp(Number.isFinite(rawBox[0])?rawBox[0]:90,40,1200);
  const by0=clamp(Number.isFinite(rawBox[1])?rawBox[1]:148,134,500);
  const bx1=clamp(Number.isFinite(rawBox[2])?rawBox[2]:1190,bx0+80,1240);
  const by1=clamp(Number.isFinite(rawBox[3])?rawBox[3]:528,by0+80,540);
  const box=[bx0,by0,bx1,by1],bw=bx1-bx0,bh=by1-by0;
  let cx=Number.isFinite(o.cx)?o.cx:(bx0+bx1)/2;
  let cy=Number.isFinite(o.cy)?o.cy:(by0+by1)/2;
  const bounds=Number.isFinite(o.bounds)&&o.bounds>0?o.bounds:3.0;
  let sc=Number.isFinite(o.scale)&&o.scale>0?o.scale:Math.min(bw,bh)/(2.25*bounds);
  const yaw=Number.isFinite(o.yaw)?o.yaw:0.52;
  const pitch=Number.isFinite(o.pitch)?o.pitch:0.38;
  const zUp=String(o.up||"y").toLowerCase()==="z";
  const fov=Number.isFinite(o.fov)&&o.fov>0?o.fov:8.5;
  const target=Array.isArray(o.target)&&o.target.length>=3?o.target:[0,0,0];
  const lRaw=Array.isArray(o.light)&&o.light.length>=3?o.light:[0.42,0.74,0.52];
  const lLen=Math.hypot(lRaw[0],lRaw[1],lRaw[2])||1;
  const lightDir=[lRaw[0]/lLen,lRaw[1]/lLen,lRaw[2]/lLen];
  const cyw=Math.cos(yaw),syw=Math.sin(yaw),cp=Math.cos(pitch),sp=Math.sin(pitch);
  const items=[],deferredLabels=[];
  const v3=p=>Array.isArray(p)&&p.length>=3&&Number.isFinite(p[0])&&Number.isFinite(p[1])&&Number.isFinite(p[2]);
  const cam=p=>{
   const dx=p[0]-target[0],dy=p[1]-target[1],dz=p[2]-target[2];
   // zUp=true: 标准数学/物理右手 Z-up（+X右、+Y向里、+Z竖直向上）映射至内部 Y-up 相机系
   const x=dx,y=zUp?dz:dy,z=zUp?-dy:dz;
   const x1=x*cyw+z*syw,z1=-x*syw+z*cyw;
   const y2=y*cp-z1*sp,z2=y*sp+z1*cp;
   return [x1,y2,z2];
  };
  const project=p=>{
   if(!v3(p))return [cx,cy,0,1];
   const [x1,y2,z2]=cam(p);
   const k=fov/Math.max(1.2,fov-z2);
   return [cx+x1*sc*k,cy-y2*sc*k,z2,k];
  };
  const shadeRgba=(colorName,shade,alpha)=>{
   const [r,g,b]=rgb(col(colorName));
   const s=clamp(shade,0.35,1.35);
   const boost=s>1?(s-1)*65:0;
   const f=Math.min(s,1);
   return `rgba(${Math.round(clamp(r*f+boost,0,255))},${Math.round(clamp(g*f+boost,0,255))},${Math.round(clamp(b*f+boost,0,255))},${clamp(alpha,0,1).toFixed(3)})`;
  };
  const blendRgba=(cLow,cHigh,u,shade,alpha)=>{
   const [r1,g1,b1]=rgb(col(cLow)),[r2,g2,b2]=rgb(col(cHigh));
   const q=clamp(u,0,1),s=clamp(shade,0.38,1.32);
   const boost=s>1?(s-1)*60:0,f=Math.min(s,1);
   const r=lerp(r1,r2,q)*f+boost,g=lerp(g1,g2,q)*f+boost,b=lerp(b1,b2,q)*f+boost;
   return `rgba(${Math.round(clamp(r,0,255))},${Math.round(clamp(g,0,255))},${Math.round(clamp(b,0,255))},${clamp(alpha,0,1).toFixed(3)})`;
  };
  const normalShade=(p0,p1,p2)=>{
   const a=cam(p0),b=cam(p1),d=cam(p2);
   const ux=b[0]-a[0],uy=b[1]-a[1],uz=b[2]-a[2];
   const vx=d[0]-a[0],vy=d[1]-a[1],vz=d[2]-a[2];
   const nx=uy*vz-uz*vy,ny=uz*vx-ux*vz,nz=ux*vy-uy*vx;
   const len=Math.hypot(nx,ny,nz)||1;
   const ndl=Math.abs((nx*lightDir[0]+ny*lightDir[1]+nz*lightDir[2])/len);
   const spec=Math.pow(Math.abs(nz/len),3)*0.18;
   return 0.44+0.68*ndl+spec;
  };
  const bilerp=(c00,c10,c11,c01,u,v)=>[
   lerp(lerp(c00[0],c10[0],u),lerp(c01[0],c11[0],u),v),
   lerp(lerp(c00[1],c10[1],u),lerp(c01[1],c11[1],u),v),
   lerp(lerp(c00[2],c10[2],u),lerp(c01[2],c11[2],u),v),
  ];
  function fit(pts3d,pad=0.84){
   if(!Array.isArray(pts3d)||!pts3d.length)return S;
   const proj=[];
   for(const p of pts3d){
    if(!v3(p))continue;
    const [x1,y2,z2]=cam(p);
    const k=fov/Math.max(1.2,fov-z2);
    proj.push([x1*k,-y2*k]);
   }
   if(!proj.length)return S;
   // 离群点保护：若少量点飞到极远处（>5倍中位半径），避免把核心 3D 主体缩成一小坨
   let usePts=proj;
   if(proj.length>=5){
    const xs=proj.map(q=>q[0]).sort((a,b)=>a-b),ys=proj.map(q=>q[1]).sort((a,b)=>a-b);
    const mx=xs[Math.floor(xs.length/2)],my=ys[Math.floor(ys.length/2)];
    const ds=proj.map(q=>Math.hypot(q[0]-mx,q[1]-my));
    const medD=ds.slice().sort((a,b)=>a-b)[Math.floor(ds.length/2)]||0.5;
    const kept=proj.filter((_,i)=>ds[i]<=Math.max(medD*5,1.5));
    if(kept.length>=3)usePts=kept;
   }
   let u0=Infinity,v0=Infinity,u1=-Infinity,v1=-Infinity;
   for(const [px,py] of usePts){
    if(px<u0)u0=px;if(px>u1)u1=px;if(py<v0)v0=py;if(py>v1)v1=py;
   }
   const spanX=Math.max(0.4,u1-u0),spanY=Math.max(0.4,v1-v0);
   sc=Math.min((bw*pad)/spanX,(bh*pad)/spanY);
   cx=(bx0+bx1)/2-((u0+u1)/2)*sc;
   cy=(by0+by1)/2-((v0+v1)/2)*sc;
   return S;
  }
  function pushQuad(pts,fillStyle,strokeStyle,strokeW,bias=0){
   const pr=pts.map(project);
   const depth=pr.reduce((s,q)=>s+q[2],0)/pr.length+bias;
   items.push({kind:"quad",depth,pts:pr,fillStyle,strokeStyle,strokeW});
  }
  function line3d(p1,p2,lo={}){
   if(!v3(p1)||!v3(p2))return S;
   const prog=clamp(lo.progress??1,0,1);
   if(prog<=0.005)return S;
   const end=[lerp(p1[0],p2[0],prog),lerp(p1[1],p2[1],prog),lerp(p1[2],p2[2],prog)];
   const steps=Math.max(1,Math.min(20,Math.round(lo.steps??8)));
   const color=lo.color||"ink",w=lo.width??2.4,alpha=clamp(lo.alpha??1,0,1);
   const dash=Array.isArray(lo.dash)?lo.dash:null,glowOn=!!lo.glow,bias=lo.bias??0.03;
   for(let i=0;i<steps;i++){
    const u0=i/steps,u1=(i+1)/steps;
    const a=[lerp(p1[0],end[0],u0),lerp(p1[1],end[1],u0),lerp(p1[2],end[2],u0)];
    const b=[lerp(p1[0],end[0],u1),lerp(p1[1],end[1],u1),lerp(p1[2],end[2],u1)];
    const pa=project(a),pb=project(b);
    items.push({kind:"line",depth:(pa[2]+pb[2])/2+bias,a:pa,b:pb,color,w,alpha,dash,glowOn,isGuide:!!lo._guide});
   }
   return S;
  }
  function arrow3d(p1,p2,ao={}){
   if(!v3(p1)||!v3(p2))return S;
   const prog=clamp(ao.progress??1,0,1);
   if(prog<=0.01)return S;
   const end=[lerp(p1[0],p2[0],prog),lerp(p1[1],p2[1],prog),lerp(p1[2],p2[2],prog)];
   line3d(p1,end,{...ao,progress:1,steps:ao.steps??6});
   const pa=project(p1),pb=project(end);
   const color=ao.color||"coral",w=ao.width??3,alpha=clamp(ao.alpha??1,0,1);
   items.push({kind:"arrowhead",depth:pb[2]+0.05,a:pa,b:pb,color,w,alpha,glowOn:!!ao.glow,isGuide:!!ao._guide});
   if(ao.label&&prog>0.85){
    deferredLabels.push({p:pb,text:String(ao.label),color:col(ao.labelColor||color),size:Math.max(18,ao.labelSize||20),dx:ao.dx??16,dy:ao.dy??-14,alpha:clamp(ao.labelAlpha??alpha,0,1)});
   }
   return S;
  }
  function curve3d(pts,co={}){
   if(!Array.isArray(pts)||pts.length<2)return S;
   const prog=clamp(co.progress??1,0,1);
   if(prog<=0.005)return S;
   const maxSeg=Math.max(1,Math.floor((pts.length-1)*prog));
   const color=co.color||"sun",w=co.width??3,alpha=clamp(co.alpha??1,0,1);
   const dash=Array.isArray(co.dash)?co.dash:null,glowOn=!!co.glow,bias=co.bias??0.05;
   // 超密曲线（如 2000 步 RK4 混沌轨线）自动均匀步进抽稀到 <=420 段，保证画面丝滑同时避免深度排序 O(N log N) 超时
   const stride=Math.max(1,Math.ceil(maxSeg/(co.maxSegments??420)));
   for(let i=0;i<maxSeg;i+=stride){
    const j=Math.min(maxSeg,i+stride);
    if(!v3(pts[i])||!v3(pts[j]))continue;
    const pa=project(pts[i]),pb=project(pts[j]);
    items.push({kind:"line",depth:(pa[2]+pb[2])/2+bias,a:pa,b:pb,color,w,alpha,dash,glowOn});
   }
   return S;
  }
  function plane3d(corners,po={}){
   if(!Array.isArray(corners)||corners.length<4||!corners.slice(0,4).every(v3))return S;
   const prog=clamp(po.progress??1,0,1);
   if(prog<=0.01)return S;
   const [c00,c10,c11,c01]=corners;
   const n=Math.max(2,Math.min(12,Math.round(po.grid??7)));
   const color=po.color||"blue",fillA=(po.fill??0.24)*prog;
   const gridA=(po.gridAlpha??0.24)*prog,borderW=po.width??2.2,borderA=(po.borderAlpha??0.88)*prog;
   const shade=normalShade(c00,c10,c01);
   for(let i=0;i<n;i++){
    for(let j=0;j<n;j++){
     const u0=i/n,u1=(i+1)/n,v0=j/n,v1=(j+1)/n;
     const q00=bilerp(c00,c10,c11,c01,u0,v0);
     const q10=bilerp(c00,c10,c11,c01,u1,v0);
     const q11=bilerp(c00,c10,c11,c01,u1,v1);
     const q01=bilerp(c00,c10,c11,c01,u0,v1);
     const cellShade=shade*(0.88+0.24*((u0+v0)/2));
     pushQuad([q00,q10,q11,q01],shadeRgba(color,cellShade,fillA),gridA>0.01?shadeRgba(color,1.2,gridA):null,0.9,0);
    }
   }
   if(borderW>0&&borderA>0.01){
    const edges=[[c00,c10],[c10,c11],[c11,c01],[c01,c00]];
    for(const [e0,e1] of edges)line3d(e0,e1,{color,width:borderW,alpha:borderA,steps:n,bias:0.015,glow:po.glow!==false});
   }
   if(po.label&&prog>0.6){
    const ci=clamp(Math.round(po.labelCorner??0),0,3);
    const lp=project(corners[ci]);
    deferredLabels.push({p:lp,text:String(po.label),color:col(color),size:Math.max(18,po.labelSize||22),dx:po.dx??18,dy:po.dy??-14,alpha:prog});
   }
   return S;
  }
  function poly3d(pts,po={}){
   if(!Array.isArray(pts)||pts.length<3||!pts.every(v3))return S;
   const prog=clamp(po.progress??1,0,1);
   if(prog<=0.01)return S;
   const color=po.color||"coral",fillA=(po.fill??0.30)*prog,w=po.width??2.8,alpha=(po.alpha??0.95)*prog;
   const shade=normalShade(pts[0],pts[1],pts[2]);
   if(pts.length===3){
    const sub=Math.max(1,Math.min(6,Math.round(po.subdivide??4)));
    const tri=(a,b,d,u,v)=>[a[0]*(1-u-v)+b[0]*u+d[0]*v,a[1]*(1-u-v)+b[1]*u+d[1]*v,a[2]*(1-u-v)+b[2]*u+d[2]*v];
    for(let i=0;i<sub;i++){
     for(let j=0;j<sub-i;j++){
      const p0=tri(pts[0],pts[1],pts[2],i/sub,j/sub);
      const p1=tri(pts[0],pts[1],pts[2],(i+1)/sub,j/sub);
      const p2=tri(pts[0],pts[1],pts[2],i/sub,(j+1)/sub);
      pushQuad([p0,p1,p2],shadeRgba(color,shade,fillA),null,0,0.02);
      if(i+j+1<sub){
       const p3=tri(pts[0],pts[1],pts[2],(i+1)/sub,(j+1)/sub);
       pushQuad([p1,p3,p2],shadeRgba(color,shade,fillA),null,0,0.02);
      }
     }
    }
   } else {
    pushQuad(pts,shadeRgba(color,shade,fillA),null,0,0.02);
   }
   for(let i=0;i<pts.length;i++){
    line3d(pts[i],pts[(i+1)%pts.length],{color,width:w,alpha,steps:4,bias:0.035,glow:!!po.glow});
   }
   return S;
  }
  function surface3d(fn,so={}){
   if(typeof fn!=="function")return S;
   const prog=clamp(so.progress??1,0,1);
   if(prog<=0.01)return S;
   const ur=Array.isArray(so.u)&&so.u.length===2?so.u:[-2,2];
   const vr=Array.isArray(so.v)&&so.v.length===2?so.v:[-2,2];
   const nu=Math.max(4,Math.min(30,Math.round(so.uSteps??so.steps??18)));
   const nv=Math.max(4,Math.min(30,Math.round(so.vSteps??so.steps??18)));
   const hIdx=zUp?2:1;
   const grid=[],rawVals=[];
   for(let i=0;i<=nu;i++){
    const row=[],u=lerp(ur[0],ur[1],i/nu);
    for(let j=0;j<=nv;j++){
     const v=lerp(vr[0],vr[1],j/nv);
     const val=fn(u,v);
     let pt;
     if(Array.isArray(val)&&val.length>=3)pt=[+val[0],+val[1],+val[2]];
     else if(Number.isFinite(val))pt=zUp?[u,v,+val]:[u,+val,v];
     else pt=null;
     if(pt&&v3(pt))rawVals.push(pt[hIdx]);
     row.push(pt&&v3(pt)?pt:null);
    }
    grid.push(row);
   }
   // 通用奇点软截断护栏：防止 1/r、1/r²、log(r)、共振峰等奇点在 3D 曲面冲顶削平或把主体压扁
   let clampLo=-Infinity,clampHi=Infinity,softKnee=0;
   if(Array.isArray(so.zClamp)&&so.zClamp.length===2&&Number.isFinite(so.zClamp[0])&&Number.isFinite(so.zClamp[1])){
    clampLo=Math.min(so.zClamp[0],so.zClamp[1]);clampHi=Math.max(so.zClamp[0],so.zClamp[1]);
    softKnee=Math.max(0.15,(clampHi-clampLo)*0.12);
   }else if(Number.isFinite(so.zClamp)&&so.zClamp>0){
    clampLo=-so.zClamp;clampHi=so.zClamp;softKnee=Math.max(0.15,so.zClamp*0.2);
   }else if(so.autoClamp!==false&&rawVals.length>=16){
    const svals=[...rawVals].sort((a,b)=>a-b);
    const q05=svals[Math.floor(svals.length*0.05)],q95=svals[Math.floor(svals.length*0.95)];
    const iqr=Math.max(0.25,q95-q05);
    const hardLo=q05-2.6*iqr,hardHi=q95+2.6*iqr;
    if(svals[0]<hardLo||svals[svals.length-1]>hardHi){
     clampLo=hardLo;clampHi=hardHi;softKnee=Math.max(0.2,iqr*0.35);
    }
   }
   const softClampVal=z=>{
    if(z>clampHi&&Number.isFinite(clampHi))return clampHi-softKnee+softKnee*Math.tanh((z-(clampHi-softKnee))/Math.max(1e-4,softKnee));
    if(z<clampLo&&Number.isFinite(clampLo))return clampLo+softKnee-softKnee*Math.tanh(((clampLo+softKnee)-z)/Math.max(1e-4,softKnee));
    return z;
   };
   const ys=[];
   for(let i=0;i<=nu;i++){
    for(let j=0;j<=nv;j++){
     const pt=grid[i][j];
     if(!pt)continue;
     if(Number.isFinite(clampLo)||Number.isFinite(clampHi))pt[hIdx]=softClampVal(pt[hIdx]);
     ys.push(pt[hIdx]);
    }
   }
   const minY=ys.length?Math.min(...ys):0,maxY=ys.length?Math.max(...ys):1;
   const spanY=Math.max(1e-5,maxY-minY);
   const cLow=so.colorLow||so.color||"blue",cHigh=so.colorHigh||so.color||"teal";
   const fillA=(so.fill??0.82)*prog,wireA=(so.wire??0.22)*prog,wireColor=so.wireColor||cHigh;
   for(let i=0;i<nu;i++){
    for(let j=0;j<nv;j++){
     const p00=grid[i][j],p10=grid[i+1][j],p11=grid[i+1][j+1],p01=grid[i][j+1];
     if(!p00||!p10||!p11||!p01)continue;
     const avgY=(p00[hIdx]+p10[hIdx]+p11[hIdx]+p01[hIdx])/4;
     const uCol=clamp((avgY-minY)/spanY,0,1);
     const sh=normalShade(p00,p10,p01);
     pushQuad([p00,p10,p11,p01],blendRgba(cLow,cHigh,uCol,sh,fillA),wireA>0.01?shadeRgba(wireColor,1.15,wireA):null,0.85,0.01);
    }
   }
   return S;
  }
  // 2D -> 3D 旋转体升维原语：将二维轮廓 pts2d=[[u,v], ...] 绕指定轴扫掠旋转（默认 0..2π*progress）
  function revolve3d(pts2d,ro={}){
   if(!Array.isArray(pts2d)||pts2d.length<2)return S;
   const clean=pts2d.filter(q=>Array.isArray(q)&&q.length>=2&&Number.isFinite(q[0])&&Number.isFinite(q[1]));
   if(clean.length<2)return S;
   const prog=clamp(ro.progress??1,0,1);
   const sweep=Math.max(0,Math.min(Math.PI*2,Number.isFinite(ro.angle)?ro.angle:Math.PI*2*prog));
   if(sweep<0.02)return S;
   const axis=String(ro.axis||(zUp?"z":"y")).toLowerCase();
   const nPhi=Math.max(4,Math.min(36,Math.round(ro.steps??24)));
   const startPhi=Number.isFinite(ro.start)?ro.start:0;
   const hIdx=zUp?2:1;
   const mapPt=(p2,phi)=>{
    const a=p2[0],b=p2[1],cp=Math.cos(phi),sp=Math.sin(phi);
    if(axis==="x")return [a,b*cp,b*sp];
    if(axis==="z")return [a*cp,a*sp,b];
    return [a*cp,b,a*sp];
   };
   const grid=[],hs=[];
   for(let i=0;i<clean.length;i++){
    const row=[];
    for(let j=0;j<=nPhi;j++){
     const phi=startPhi+sweep*(j/nPhi);
     const pt=mapPt(clean[i],phi);
     hs.push(pt[hIdx]);
     row.push(pt);
    }
    grid.push(row);
   }
   const minH=hs.length?Math.min(...hs):0,maxH=hs.length?Math.max(...hs):1;
   const spanH=Math.max(1e-5,maxH-minH);
   const cLow=ro.colorLow||ro.color||"blue",cHigh=ro.colorHigh||ro.color||"teal";
   const fillA=clamp(ro.fill??0.46,0,1),wireA=clamp(ro.wire??0.22,0,1),wireColor=ro.wireColor||cHigh;
   for(let i=0;i<clean.length-1;i++){
    for(let j=0;j<nPhi;j++){
     const p00=grid[i][j],p10=grid[i+1][j],p11=grid[i+1][j+1],p01=grid[i][j+1];
     const avgH=(p00[hIdx]+p10[hIdx]+p11[hIdx]+p01[hIdx])/4;
     const uCol=clamp((avgH-minH)/spanH,0,1);
     const sh=normalShade(p00,p10,p01);
     pushQuad([p00,p10,p11,p01],blendRgba(cLow,cHigh,uCol,sh,fillA),wireA>0.01?shadeRgba(wireColor,1.15,wireA):null,0.85,0.01);
    }
   }
   return S;
  }
  function floorGrid3d(go={}){
   const lvl=zUp?(Number.isFinite(go.z)?go.z:(Number.isFinite(go.y)?go.y:-1.5)):(Number.isFinite(go.y)?go.y:-1.5);
   const r=Array.isArray(go.range)&&go.range.length===2?go.range:[-2.6,2.6];
   const step=Number.isFinite(go.step)&&go.step>0?go.step:0.65;
   const alpha=clamp(go.alpha??0.20,0,1),color=go.color||"muted";
   const n=Math.min(16,Math.max(2,Math.round((r[1]-r[0])/step)));
   for(let i=0;i<=n;i++){
    const v=lerp(r[0],r[1],i/n);
    if(zUp){
     line3d([r[0],v,lvl],[r[1],v,lvl],{color,width:1,alpha,steps:4,bias:-0.05,_guide:true});
     line3d([v,r[0],lvl],[v,r[1],lvl],{color,width:1,alpha,steps:4,bias:-0.05,_guide:true});
    }else{
     line3d([r[0],lvl,v],[r[1],lvl,v],{color,width:1,alpha,steps:4,bias:-0.05,_guide:true});
     line3d([v,lvl,r[0]],[v,lvl,r[1]],{color,width:1,alpha,steps:4,bias:-0.05,_guide:true});
    }
   }
   return S;
  }
  function axes3d(ao={}){
   const r=Array.isArray(ao.range)&&ao.range.length===2?ao.range:[-2.2,2.2];
   const labs=Array.isArray(ao.labels)?ao.labels:["x","y","z"];
   const alpha=clamp(ao.alpha??0.55,0,1),color=ao.color||"muted";
   arrow3d([r[0],0,0],[r[1],0,0],{color,width:1.6,alpha,label:labs[0]||"",labelAlpha:1,dx:12,dy:6,_guide:true});
   arrow3d([0,r[0],0],[0,r[1],0],{color,width:1.6,alpha,label:labs[1]||"",labelAlpha:1,dx:zUp?12:10,dy:zUp?8:-12,_guide:true});
   arrow3d([0,0,r[0]],[0,0,r[1]],{color,width:1.6,alpha,label:labs[2]||"",labelAlpha:1,dx:zUp?10:12,dy:zUp?-12:8,_guide:true});
   return S;
  }
  function point3d(p3,po={}){
   if(!v3(p3))return S;
   const prog=clamp(po.progress??1,0,1);
   if(prog<=0.01)return S;
   const pr=project(p3);
   const color=po.color||"sun",r=(po.r??6.5)*clamp(pr[3],0.65,1.45)*prog;
   const alpha=clamp(po.alpha??1,0,1);
   items.push({kind:"point",depth:pr[2]+0.08,p:pr,r,color,alpha,glowOn:po.glow!==false,ringOn:!!po.ring});
   if(po.label&&prog>0.65){
    deferredLabels.push({p:pr,text:String(po.label),color:col(po.labelColor||color),size:Math.max(18,po.labelSize||21),dx:po.dx??18,dy:po.dy??-16,alpha});
   }
   return S;
  }
  function intersect3d(a1,a2,b1,b2){
   if(!v3(a1)||!v3(a2)||!v3(b1)||!v3(b2))return null;
   const u=[a2[0]-a1[0],a2[1]-a1[1],a2[2]-a1[2]];
   const v=[b2[0]-b1[0],b2[1]-b1[1],b2[2]-b1[2]];
   const w=[a1[0]-b1[0],a1[1]-b1[1],a1[2]-b1[2]];
   const a=u[0]*u[0]+u[1]*u[1]+u[2]*u[2];
   const b=u[0]*v[0]+u[1]*v[1]+u[2]*v[2];
   const cc=v[0]*v[0]+v[1]*v[1]+v[2]*v[2];
   const d=u[0]*w[0]+u[1]*w[1]+u[2]*w[2];
   const e=v[0]*w[0]+v[1]*w[1]+v[2]*w[2];
   const den=a*cc-b*b;
   if(!Number.isFinite(den)||Math.abs(den)<1e-8)return null;
   const s=(b*e-cc*d)/den,t=(a*e-b*d)/den;
   const pA=[a1[0]+s*u[0],a1[1]+s*u[1],a1[2]+s*u[2]];
   const pB=[b1[0]+t*v[0],b1[1]+t*v[1],b1[2]+t*v[2]];
   const out=[(pA[0]+pB[0])/2,(pA[1]+pB[1])/2,(pA[2]+pB[2])/2];
   return v3(out)?out:null;
  }
  function render(){
   // 通用 3D 视口防裁切护栏：若前景 3D 物体（曲面/圆柱/探测器/轨线）投影超出 S.box 边界，
   // 自动等比微缩并拉回 S.box 安全内框，彻底杜绝 S.fit 漏传运动点导致物体顶边/右边被 c.clip() 切掉一截！
   let autoRescued=false;
   if(o.autoFit!==false){
    let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;
    const acc=(px,py,pad=0)=>{
     if(!Number.isFinite(px)||!Number.isFinite(py))return;
     if(px-pad<minX)minX=px-pad;if(px+pad>maxX)maxX=px+pad;
     if(py-pad<minY)minY=py-pad;if(py+pad>maxY)maxY=py+pad;
    };
    for(const it of items){
     if(it.isGuide)continue;
     if(it.kind==="quad"){for(const q of it.pts)acc(q[0],q[1],1);}
     else if(it.kind==="line"){acc(it.a[0],it.a[1],it.w*0.6);acc(it.b[0],it.b[1],it.w*0.6);}
     else if(it.kind==="arrowhead"){acc(it.b[0],it.b[1],6);}
     else if(it.kind==="point"){acc(it.p[0],it.p[1],Math.max(4,it.r));}
    }
    const sx0=bx0+12,sy0=by0+14,sx1=bx1-12,sy1=by1-12;
    const availW=Math.max(40,sx1-sx0),availH=Math.max(40,sy1-sy0);
    if(Number.isFinite(minX)&&(minX<sx0-1||minY<sy0-1||maxX>sx1+1||maxY>sy1+1)){
     const spanX=Math.max(1,maxX-minX),spanY=Math.max(1,maxY-minY);
     const k=clamp(Math.min(1,availW/spanX,availH/spanY),0.45,1);
     const fcx=(minX+maxX)/2,fcy=(minY+maxY)/2;
     let dx=fcx-fcx*k,dy=fcy-fcy*k;
     if(spanX*k>=availW-2){dx=(sx0+sx1)/2-fcx*k;}
     else{
      const lx=minX*k+dx,rx=maxX*k+dx;
      if(lx<sx0)dx+=sx0-lx;else if(rx>sx1)dx-=rx-sx1;
     }
     if(spanY*k>=availH-2){dy=(sy0+sy1)/2-fcy*k;}
     else{
      const ty0=minY*k+dy,by0_=maxY*k+dy;
      if(ty0<sy0)dy+=sy0-ty0;else if(by0_>sy1)dy-=by0_-sy1;
     }
     if(minY*k+dy<sy0)dy=sy0-minY*k;
     const xform=p=>[p[0]*k+dx,p[1]*k+dy,p[2],p[3]];
     for(const it of items){
      if(it.kind==="quad")it.pts=it.pts.map(xform);
      else if(it.kind==="line"||it.kind==="arrowhead"){it.a=xform(it.a);it.b=xform(it.b);}
      else if(it.kind==="point"){it.p=xform(it.p);it.r*=k;}
     }
     for(const lb of deferredLabels)lb.p=xform(lb.p);
     autoRescued=true;
    }
   }
   items.sort((x,y)=>x.depth-y.depth);
   c.save();
   c.beginPath();c.rect(bx0,by0,bw,bh);c.clip();
   inkOff++;
   try{
   for(const it of items){
    if(it.kind==="quad"){
     c.beginPath();c.moveTo(it.pts[0][0],it.pts[0][1]);
     for(let i=1;i<it.pts.length;i++)c.lineTo(it.pts[i][0],it.pts[i][1]);
     c.closePath();
     if(it.fillStyle){c.fillStyle=it.fillStyle;c.fill();}
     if(it.strokeStyle&&it.strokeW>0){c.strokeStyle=it.strokeStyle;c.lineWidth=it.strokeW;c.stroke();}
    }else if(it.kind==="line"){
     c.save();c.lineCap="round";
     if(it.dash)c.setLineDash(it.dash);
     if(it.glowOn){
      c.strokeStyle=tint(it.color,0.28*it.alpha);c.lineWidth=it.w*2.6;
      c.beginPath();c.moveTo(it.a[0],it.a[1]);c.lineTo(it.b[0],it.b[1]);c.stroke();
     }
     c.strokeStyle=tint(it.color,it.alpha);c.lineWidth=it.w;
     c.beginPath();c.moveTo(it.a[0],it.a[1]);c.lineTo(it.b[0],it.b[1]);c.stroke();
     c.restore();
    }else if(it.kind==="arrowhead"){
     const ang=Math.atan2(it.b[1]-it.a[1],it.b[0]-it.a[0]);
     const hl=Math.max(9,it.w*3.4);
     c.save();c.fillStyle=tint(it.color,it.alpha);
     c.beginPath();c.moveTo(it.b[0],it.b[1]);
     c.lineTo(it.b[0]-hl*Math.cos(ang-0.42),it.b[1]-hl*Math.sin(ang-0.42));
     c.lineTo(it.b[0]-hl*Math.cos(ang+0.42),it.b[1]-hl*Math.sin(ang+0.42));
     c.closePath();c.fill();c.restore();
    }else if(it.kind==="point"){
     const [px,py]=it.p,r=Math.max(2,it.r);
     c.save();
     if(it.glowOn){
      const gg=c.createRadialGradient(px,py,r*0.2,px,py,r*2.8);
      gg.addColorStop(0,tint(it.color,0.55*it.alpha));
      gg.addColorStop(1,tint(it.color,0));
      c.fillStyle=gg;c.beginPath();c.arc(px,py,r*2.8,0,Math.PI*2);c.fill();
     }
     const sg=c.createRadialGradient(px-r*0.3,py-r*0.3,r*0.1,px,py,r);
     sg.addColorStop(0,"rgba(255,255,255,0.92)");
     sg.addColorStop(0.42,tint(it.color,it.alpha));
     sg.addColorStop(1,shadeRgba(it.color,0.52,it.alpha));
     c.fillStyle=sg;c.beginPath();c.arc(px,py,r,0,Math.PI*2);c.fill();
     if(it.ringOn){
      c.strokeStyle=tint(it.color,0.75*it.alpha);c.lineWidth=2;
      c.beginPath();c.arc(px,py,r*1.85,0,Math.PI*2);c.stroke();
     }
     c.restore();
    }
   }
   }finally{inkOff--;}
   c.restore();
   if(items.length){
    const tr=c.getTransform(),pts=[[bx0,by0],[bx1,by1]].map(([px,py])=>new DOMPoint(px,py).matrixTransform(tr));
    const bb=[Math.min(pts[0].x,pts[1].x),Math.min(pts[0].y,pts[1].y),Math.max(pts[0].x,pts[1].x),Math.max(pts[0].y,pts[1].y)];
    if(tracking)ink.push(bb);
    if(measuringStageFit)stageMeasureBoxes.push(bb);
   }
   const dark=standard.theme==="dark";
   const placedBoxes=[];
   for(const lb of deferredLabels){
    let lx=clamp(lb.p[0]+lb.dx,bx0+26,bx1-26);
    let ly=clamp(lb.p[1]+lb.dy,by0+22,by1-20);
    c.save();c.font=`600 ${lb.size}px ${FONTS.sans}`;const tw=c.measureText(lb.text).width;c.restore();
    const pw=tw+14,ph=lb.size+8;
    // 轻量避让：防止相邻 3D 顶点标签互相重叠
    for(let k=0;k<4;k++){
     const hit=placedBoxes.find(b=>Math.abs(lx-b[0])<(pw+b[2])/2+4&&Math.abs(ly-b[1])<(ph+b[3])/2+3);
     if(!hit)break;
     ly=clamp(ly+(ly<=hit[1]?-ph-4:ph+4),by0+22,by1-20);
    }
    placedBoxes.push([lx,ly,pw,ph]);
    c.save();c.globalAlpha*=lb.alpha;
    inkOff++;
    try{
     rr(c,lx-pw/2,ly-ph/2,pw,ph,7);
     c.fillStyle=suppressText?standard.palette.paper:(dark?"rgba(12,18,30,0.88)":"rgba(255,253,249,0.92)");
     c.fill();
     if(!suppressText){c.strokeStyle=tint(lb.color,0.48);c.lineWidth=1;c.stroke();}
    }finally{inkOff--;}
    noAvoid=true;
    try{text(c,lb.text,lx,ly,lb.size,lb.color,"center","sans",600);if(labels.length)labels[labels.length-1].role="scene3d_pill";}finally{noAvoid=false;}
    c.restore();
   }
   return {box,count:items.length,autoRescued};
  }
  const S={box,fit,project,intersect3d,floorGrid:floorGrid3d,axes:axes3d,plane:plane3d,poly:poly3d,surface:surface3d,revolve:revolve3d,line:line3d,arrow:arrow3d,curve:curve3d,point:point3d,render};
  return S;
 }
 // ---- Problem-solving primitives: A.grid & A.tree --------------------------------
 // A.grid(ctx, [x0,y0,x1,y1], {rows, cols, gap, radius, checker, cells, cellFn, rowLabels, colLabels, progress})
 // Clean chessboard / sample-space / seat-matrix / building-floor grid with per-cell styling and helper cell(r,c).
 function grid(c,box,o={}){
  if(!Array.isArray(box)||box.length!==4||!box.every(Number.isFinite)){
   throw Error("A.grid box must be a finite [x0, y0, x1, y1] array (e.g. [140, 175, 620, 505])");
  }
  if(box[2]<box[0]||(box[3]<box[1]&&box[3]<130)){
   throw Error(`A.grid box [${box.join(",")}] must be corners [x0, y0, x1, y1] with x0 < x1 and y0 < y1 — NOT [x, y, width, height]!`);
  }
  box=normBox(box);
  const p=standard.palette,dark=standard.theme==="dark",[x0,y0,x1,y1]=box;
  const rows=Math.max(1,Math.min(20,Math.round(o.rows||4))),cols=Math.max(1,Math.min(20,Math.round(o.cols||4)));
  const gap=Math.max(0,Math.min(12,o.gap??4)),rad=Math.max(0,Math.min(10,o.radius??5)),q=clamp(o.progress??1);
  const cw=(x1-x0-gap*(cols-1))/cols,ch=(y1-y0-gap*(rows-1))/rows;
  const cellBox=(r,k)=>{const x=x0+k*(cw+gap),y=y0+r*(ch+gap);return {x,y,w:cw,h:ch,cx:x+cw/2,cy:y+ch/2};};
  const lookup=(r,k)=>{
   if(typeof o.cellFn==="function")return o.cellFn(r,k)||{};
   if(Array.isArray(o.cells)&&Array.isArray(o.cells[r]))return o.cells[r][k]||{};
   if(o.cells&&typeof o.cells==="object")return o.cells[`${r},${k}`]||o.cells[`${r}_${k}`]||{};
   return {};
  };
  const total=rows*cols;
  if(measuringStageFit)stageMeasureBoxes.push(box);
  c.save();
  for(let r=0;r<rows;r++){
   for(let k=0;k<cols;k++){
    const idx=r*cols+k;
    const cq=q>=0.99?1:clamp(q*(total+2)-idx*0.65);
    if(cq<=0.01)continue;
    const cb=cellBox(r,k),spec=lookup(r,k);
    if(spec.hidden)continue;
    const baseCol=spec.color?col(spec.color):null;
    const a=(spec.alpha??1)*ease(cq);
    c.save();
    c.globalAlpha*=a;
    rr(c,cb.x,cb.y,cb.w,cb.h,rad);
    if(baseCol){
     c.fillStyle=tint(baseCol,spec.fill??(dark?0.28:0.20));
    }else if(o.checker){
     const even=(r+k)%2===0;
     c.fillStyle=dark?(even?"rgba(226,232,240,0.14)":"rgba(15,23,42,0.55)"):(even?"rgba(32,50,71,0.05)":"rgba(32,50,71,0.16)");
    }else{
     c.fillStyle=dark?"rgba(255,255,255,0.04)":"rgba(32,50,71,0.04)";
    }
    inkOff++;try{c.fill();}finally{inkOff--;}
    c.strokeStyle=spec.highlight?col(spec.highlight===true?(spec.color||"sun"):spec.highlight):(baseCol?tint(baseCol,0.75):tint(p.muted,0.35));
    c.lineWidth=spec.highlight?2.6:1.1;
    inkOff++;try{c.stroke();}finally{inkOff--;}
    if(spec.crossed){
     c.strokeStyle=col(spec.crossColor||"coral");c.lineWidth=2.2;
     c.beginPath();c.moveTo(cb.x+6,cb.y+6);c.lineTo(cb.x+cb.w-6,cb.y+cb.h-6);
     c.moveTo(cb.x+cb.w-6,cb.y+6);c.lineTo(cb.x+6,cb.y+cb.h-6);
     inkOff++;try{c.stroke();}finally{inkOff--;}
    }
    if(spec.label!=null&&String(spec.label)!==""&&Math.min(cb.w,cb.h)>=30){
     const topLeft=spec.labelPos==="top-left"||o.labelPos==="top-left";
     const sz=topLeft?18:Math.max(18,Math.min(22,Math.floor(Math.min(cb.w,cb.h)*0.42)));
     const lx=topLeft?(cb.x+12):cb.cx;
     const ly=topLeft?(cb.y+20):cb.cy;
     const la=topLeft?"left":"center";
     noAvoid=true;try{text(c,String(spec.label),lx,ly,sz,spec.textColor?col(spec.textColor):(topLeft?p.muted:(spec.highlight?col("ink"):p.ink)),la,"sans");}finally{noAvoid=false;}
    }
    c.restore();
   }
  }
  c.restore();
  if(Array.isArray(o.colLabels)&&q>=0.9){
   o.colLabels.slice(0,cols).forEach((lb,k)=>{if(lb!=null&&String(lb)!==""){const cb=cellBox(0,k);text(c,String(lb),cb.cx,y0-18,18,p.muted,"center","sans");}});
  }
  if(Array.isArray(o.rowLabels)&&q>=0.9){
   o.rowLabels.slice(0,rows).forEach((lb,r)=>{if(lb!=null&&String(lb)!==""){const cb=cellBox(r,0);text(c,String(lb),x0-14,cb.cy,18,p.muted,"right","sans");}});
  }
  if(tracking)ink.push(box);
  stageBoxes.push({kind:"diagram",id:"grid_"+(++cardSeq),label:"A.grid",box:deviceBox(c,box[0],box[1],box[2],box[3]),alpha:c.globalAlpha});
  return {box,rows,cols,cell:cellBox};
 }

 // A.tree(ctx, [x0,y0,x1,y1], root, {direction:"down"|"right", nodeW, nodeH, progress})
 // Probability / decision / backward-induction tree with zero-overlap leaf layout and pill-backed edge labels.
 function tree(c,box,root,o={}){
  if(!Array.isArray(box)||box.length!==4||!box.every(Number.isFinite)){
   throw Error("A.tree box must be a finite [x0, y0, x1, y1] array (e.g. [110, 175, 1170, 515])");
  }
  if(box[2]<box[0]||(box[3]<box[1]&&box[3]<130)){
   throw Error(`A.tree box [${box.join(",")}] must be corners [x0, y0, x1, y1] with x0 < x1 and y0 < y1 — NOT [x, y, width, height]!`);
  }
  if(!root||typeof root!=="object")return {box:normBox(box),nodes:{}};
  box=normBox(box);
  const p=standard.palette,dark=standard.theme==="dark",[x0,y0,x1,y1]=box;
  const dir=o.direction==="right"?"right":"down",q=clamp(o.progress??1);
  // Build layout tree
  let seq=0,maxDepth=0,leaves=0;
  function build(n,depth,parent){
   maxDepth=Math.max(maxDepth,depth);
   const kids=Array.isArray(n.children)?n.children.filter(k=>k&&typeof k==="object"):[];
   const item={id:String(n.id||`n${++seq}`),raw:n,depth,parent,children:[],leafIdx:0};
   if(!kids.length){item.leafIdx=leaves++;}
   else{
    item.children=kids.map(k=>build(k,depth+1,item));
    item.leafIdx=(item.children[0].leafIdx+item.children[item.children.length-1].leafIdx)/2;
   }
   return item;
  }
  const treeRoot=build(root,0,null);
  const leafSpan=Math.max(1,leaves);
  const depthSpan=Math.max(1,maxDepth);
  const autoW=dir==="right"?Math.min(185,Math.max(96,(x1-x0)/(depthSpan+1)*0.68)):Math.min(195,Math.max(92,(x1-x0)/leafSpan-18));
  const autoH=dir==="right"?Math.min(64,Math.max(46,(y1-y0)/leafSpan-10)):Math.min(66,Math.max(46,(y1-y0)/(depthSpan+1)*0.58));
  const nw=o.nodeW||autoW,nh=o.nodeH||autoH;
  const maxNodeW=dir==="right"
   ?Math.max(nw,Math.min(340,maxDepth?(x1-x0)/(maxDepth+0.25)-18:(x1-x0)-12))
   :Math.max(nw,Math.min(340,leaves>1?(x1-x0)/leaves-8:(x1-x0)-12));
  const measureNodeW=(lbl,sub)=>{
   let w=0;
   c.save();
   if(lbl){c.font=`600 18px ${FONTS.sans}`;w=Math.max(w,c.measureText(lbl).width);}
   if(sub){c.font=`400 18px ${FONTS.sans}`;w=Math.max(w,c.measureText(sub).width);}
   c.restore();
   return w?w+28:0;
  };
  const all=[];
  function assign(it){
   const uDepth=maxDepth?it.depth/maxDepth:0.5;
   const uLeaf=leaves>1?it.leafIdx/(leaves-1):0.5;
   const lbl=String(it.raw.label??""),sub=String(it.raw.sub??"");
   const needW=measureNodeW(lbl,sub);
   const iw=Math.min(maxNodeW,Math.max(nw,needW));
   const ih=nh;
   if(dir==="right"){
    it.cx=lerp(x0+nw/2+6,x1-nw/2-6,uDepth);
    it.cy=lerp(y0+ih/2+6,y1-ih/2-6,uLeaf);
   }else{
    it.cx=lerp(x0+nw/2+6,x1-nw/2-6,uLeaf);
    it.cy=lerp(y0+ih/2+6,y1-ih/2-6,uDepth);
   }
   it.cx=clamp(it.cx,x0+iw/2+4,x1-iw/2-4);
   it.x=it.cx-iw/2;it.y=it.cy-ih/2;it.w=iw;it.h=ih;
   all.push(it);
   it.children.forEach(assign);
  }
  assign(treeRoot);
  if(measuringStageFit)stageMeasureBoxes.push(box);
  const depthAlpha=d=>q>=0.99?1:clamp(q*(maxDepth+1.3)-d*0.85);
  // 1. Edges + pill edge labels
  for(const it of all){
   if(!it.parent)continue;
   const eq=depthAlpha(it.depth-0.35);
   if(eq<=0.01)continue;
   const pa=it.parent,dim=Boolean(it.raw.dim||pa.raw.dim),hi=Boolean(it.raw.highlight);
   const colr=col(it.raw.edgeColor||it.raw.color||(hi?"sun":"muted"));
   const sx=dir==="right"?pa.x+pa.w:pa.cx,sy=dir==="right"?pa.cy:pa.y+pa.h;
   const ex=dir==="right"?it.x:it.cx,ey=dir==="right"?it.cy:it.y;
   const mx=dir==="right"?lerp(sx,ex,0.5):sx,my=dir==="right"?sy:lerp(sy,ey,0.5);
   const mx2=dir==="right"?lerp(sx,ex,0.5):ex,my2=dir==="right"?ey:lerp(sy,ey,0.5);
   c.save();
   c.globalAlpha*=(dim?0.26:0.92)*ease(eq);
   c.strokeStyle=colr;c.lineWidth=hi?3.2:2.0;
   if(hi){c.shadowColor=colr;c.shadowBlur=10;}
   c.beginPath();c.moveTo(sx,sy);c.bezierCurveTo(mx,my,mx2,my2,ex,ey);
   inkOff++;try{c.stroke();}finally{inkOff--;}
   c.restore();
   const edgeTxt=it.raw.edge!=null?String(it.raw.edge):"";
   if(edgeTxt&&eq>=0.75){
    const lx=lerp(sx,ex,0.5),ly=lerp(sy,ey,0.5);
    c.save();c.font=`500 18px ${FONTS.sans}`;const tw=c.measureText(edgeTxt).width;c.restore();
    const pw=tw+16,ph=26;
    c.save();
    c.globalAlpha*=ease(eq);
    rr(c,lx-pw/2,ly-ph/2,pw,ph,8);
    c.fillStyle=p.paper;
    inkOff++;try{c.fill();}finally{inkOff--;}
    c.strokeStyle=tint(colr,dim?0.22:(hi?0.85:0.45));c.lineWidth=hi?1.6:1.0;
    inkOff++;try{c.stroke();}finally{inkOff--;}
    noAvoid=true;try{text(c,edgeTxt,lx,ly,18,dim?p.muted:(hi?colr:p.ink),"center","sans",600);}finally{noAvoid=false;}
    c.restore();
   }
  }
  // 2. Nodes
  const nodesMap={};
  for(const it of all){
   const nq=depthAlpha(it.depth);
   nodesMap[it.id]={x:it.x,y:it.y,w:it.w,h:it.h,cx:it.cx,cy:it.cy};
   if(nq<=0.01)continue;
   const dim=Boolean(it.raw.dim),hi=Boolean(it.raw.highlight);
   const accent=col(it.raw.color||(hi?"sun":"blue"));
   const lbl=String(it.raw.label??""),sub=String(it.raw.sub??"");
   c.save();
   c.globalAlpha*=ease(nq);
   rr(c,it.x,it.y,it.w,it.h,12);
   c.fillStyle=dim?(dark?"rgba(15,21,32,0.55)":"rgba(240,236,228,0.65)"):(hi?tint(accent,dark?0.24:0.16):(dark?"rgba(24,33,48,0.94)":"rgba(255,253,249,0.98)"));
   inkOff++;try{c.fill();}finally{inkOff--;}
   c.strokeStyle=dim?tint(p.muted,0.28):(hi?accent:tint(accent,0.62));c.lineWidth=hi?2.4:(dim?1.0:1.4);
   inkOff++;try{c.stroke();}finally{inkOff--;}
   noAvoid=true;
   try{
    const mainCol=dim?p.muted:p.ink;
    const subCol=p.muted;
    if(lbl&&sub){
     const dy=Math.min(12,Math.max(10,Math.round((it.h-22)/2)));
     text(c,lbl,it.cx,it.cy-dy,18,mainCol,"center","sans",600);
     text(c,sub,it.cx,it.cy+dy,18,subCol,"center","sans",400);
    }else if(lbl){
     text(c,lbl,it.cx,it.cy,18,mainCol,"center","sans",600);
    }
   }finally{noAvoid=false;}
   c.restore();
  }
  if(tracking)ink.push(box);
  stageBoxes.push({kind:"diagram",id:"tree_"+(++cardSeq),label:"A.tree",box:deviceBox(c,box[0],box[1],box[2],box[3]),alpha:c.globalAlpha});
  return {box,nodes:nodesMap};
 }

 // A.crossOut(ctx, x, y, w, h, {color:"coral", width:4.5, progress:1}): intentional semantic rejection X
 // Drawn with inkOff++ so it does not trigger false-positive text_over_graphics when crossing out a wrong intuition.
 function crossOut(c,x,y,w,h,o={}){
  const q=clamp(o.progress??1);
  if(q<=0.01||suppressText)return boxOf(x,y,w,h);
  const cc=col(o.color||"coral"),lw=o.width??4.5;
  const q1=clamp(q*2),q2=clamp(q*2-1);
  c.save();c.strokeStyle=cc;c.lineWidth=lw;c.lineCap="round";
  inkOff++;
  try{
   c.beginPath();c.moveTo(x,y);c.lineTo(lerp(x,x+w,q1),lerp(y,y+h,q1));c.stroke();
   if(q2>0){c.beginPath();c.moveTo(x+w,y);c.lineTo(lerp(x+w,x,q2),lerp(y,y+h,q2));c.stroke();}
  }finally{inkOff--;}
  c.restore();
  return boxOf(x,y,w,h);
 }

 // A.heatmap(ctx, axOrBox, fn(x,y), {x, y, cols, rows, palette, zRange, alpha, progress})
 // 通用二维连续标量场/波动干涉/电势/密度热图原语：离屏小画布双线性插值平滑渲染，自动抗奇点且不误报 text_over_graphics。
 function heatmap(c,axOrBox,fn,o={}){
  if(typeof fn!=="function")return null;
  const prog=clamp(o.progress??1,0,1);
  if(prog<=0.01)return null;
  const box=normBox(axOrBox&&axOrBox.box?axOrBox.box:axOrBox);
  if(!Array.isArray(box)||box.length!==4||!box.every(Number.isFinite))return null;
  const [x0,y0,x1,y1]=box,bw=x1-x0,bh=y1-y0;
  if(bw<8||bh<8)return null;
  const xr=o.x||o.xRange||(axOrBox&&axOrBox.x)||[-1,1];
  const yr=o.y||o.yRange||(axOrBox&&axOrBox.y)||[-1,1];
  const cols=Math.max(16,Math.min(128,Math.round(o.cols??76)));
  const rows=Math.max(16,Math.min(96,Math.round(o.rows??54)));
  const vals=new Float64Array(cols*rows);
  const finite=[];
  for(let r=0;r<rows;r++){
   const wy=lerp(yr[1],yr[0],(r+0.5)/rows);
   for(let k=0;k<cols;k++){
    const wx=lerp(xr[0],xr[1],(k+0.5)/cols);
    const v=fn(wx,wy);
    if(Number.isFinite(v)){vals[r*cols+k]=v;finite.push(v);}else vals[r*cols+k]=NaN;
   }
  }
  let zLo=-1,zHi=1;
  if(Array.isArray(o.zRange)&&o.zRange.length===2&&Number.isFinite(o.zRange[0])&&Number.isFinite(o.zRange[1])){
   zLo=o.zRange[0];zHi=o.zRange[1];
  }else if(finite.length){
   finite.sort((a,b)=>a-b);
   const p04=finite[Math.floor(finite.length*0.04)],p96=finite[Math.floor(finite.length*0.96)];
   if(p04<0&&p96>0&&(o.symmetric!==false)){
    const m=Math.max(1e-5,Math.abs(p04),Math.abs(p96));zLo=-m;zHi=m;
   }else{zLo=p04;zHi=Math.max(p04+1e-5,p96);}
  }
  const span=Math.max(1e-6,zHi-zLo);
  const pal=String(o.palette||"wave").toLowerCase();
  const stops=pal==="diverging"
   ? [[52,126,214],[15,24,42],[232,102,92]]
   : pal==="heat"
   ? [[12,18,34],[182,66,78],[246,196,88]]
   : [[16,38,76],[36,158,166],[244,200,96]];
  const sampleStop=u=>{
   const s=clamp(u,0,1)*2,idx=s>=1?1:0,f=s-idx;
   const a=stops[idx],b=stops[idx+1];
   return [Math.round(lerp(a[0],b[0],f)),Math.round(lerp(a[1],b[1],f)),Math.round(lerp(a[2],b[2],f))];
  };
  const off=document.createElement("canvas");off.width=cols;off.height=rows;
  const oc=off.getContext("2d");const img=oc.createImageData(cols,rows);const buf=img.data;
  const baseAlpha=clamp((o.alpha??0.72)*prog,0,1);
  for(let i=0;i<vals.length;i++){
   const v=vals[i];
   if(!Number.isFinite(v)){buf[i*4+3]=0;continue;}
   const u=clamp((v-zLo)/span,0,1);
   const [R,G,B]=sampleStop(u);
   buf[i*4]=R;buf[i*4+1]=G;buf[i*4+2]=B;buf[i*4+3]=Math.round(255*baseAlpha);
  }
  oc.putImageData(img,0,0);
  c.save();
  inkOff++;
  try{
   c.beginPath();c.rect(x0,y0,bw,bh);c.clip();
   c.imageSmoothingEnabled=true;
   c.drawImage(off,x0,y0,bw,bh);
  }finally{inkOff--;}
  c.restore();
  if(tracking)ink.push(box);
  if(measuringStageFit)stageMeasureBoxes.push(box);
  return {box,zRange:[zLo,zHi]};
 }

 // ---- Humanities & Cartography Primitives: A.map & A.excerpt ---------------------------------
 // A.map(ctx, [x0,y0,x1,y1], {preset, bounds, rivers, mountains, graticule, year, eraSub})
 // 离线 Natural Earth 真地理底图（海岸线+水系+山脉+102处历史地名词典+疆域演进+动态行军箭头+年代标尺）。
 function _pushSTIssue(kind,textVal,evidence,bounds){
  if(suppressText||measuringStageFit)return;
  spatioTemporalIssues.push({
   kind:String(kind||"spatio_temporal"),
   text:String(textVal||"").slice(0,48),
   evidence:String(evidence||kind).slice(0,280),
   ...(Array.isArray(bounds)&&bounds.length===4?{bounds}:{}),
  });
 }
 function _resolveGeoPlace(ref){
  if(Array.isArray(ref)&&ref.length>=2&&Number.isFinite(Number(ref[0]))&&Number.isFinite(Number(ref[1]))){
   return {lon:Number(ref[0]),lat:Number(ref[1]),name:"",kind:"city"};
  }
  const hasCJK=s=>/[\u4e00-\u9fff]/.test(String(s||""));
  if(typeof ref==="string"){
   const key=ref.trim();
   if(!key)return null;
   const low=key.toLowerCase();
   // 1. Check shot-injected Stage 0.3 extra_places FIRST (zero silent drops for ledger places!)
   const extras=(payload&&payload.shot&&payload.shot.extra_places)||[];
   if(Array.isArray(extras)){
    for(const ep of extras){
     if(!ep||typeof ep!=="object")continue;
     const en=String(ep.name||"").trim();
     const cn=String(ep.canonical_name||"").trim();
     const als=Array.isArray(ep.aliases)?ep.aliases:[];
     const hit=(en&&en.toLowerCase()===low)||(cn&&cn.toLowerCase()===low)||als.some(a=>String(a||"").trim().toLowerCase()===low);
     if(hit&&Number.isFinite(Number(ep.lon))&&Number.isFinite(Number(ep.lat))){
      // Preserve caller's period-accurate CJK name (e.g., "汴京" stays "汴京", never downgraded to "大梁"!)
      return {lon:Number(ep.lon),lat:Number(ep.lat),name:hasCJK(key)?key:(en||key),kind:String(ep.kind||"city")};
     }
    }
   }
   // 2. Fall back to offline compiled Natural Earth gazetteer
   const atlas=window.__GEO_ATLAS||{};
   const gaz=atlas.gazetteer||{};
   if(gaz[key])return {lon:gaz[key].lon,lat:gaz[key].lat,name:key,kind:gaz[key].kind||"city"};
   for(const [k,v] of Object.entries(gaz)){
    if(k.toLowerCase()===low||(Array.isArray(v.aliases)&&v.aliases.some(a=>String(a).toLowerCase()===low))){
     return {lon:v.lon,lat:v.lat,name:hasCJK(key)?key:k,kind:v.kind||"city"};
    }
   }
   return null;
  }
  if(ref&&typeof ref==="object"&&Number.isFinite(Number(ref.lon))&&Number.isFinite(Number(ref.lat))){
   return {lon:Number(ref.lon),lat:Number(ref.lat),name:String(ref.name||""),kind:String(ref.kind||"city")};
  }
  return null;
 }
 function _resolveGeoPlaceStrict(ref,callerTag){
  const res=_resolveGeoPlace(ref);
  if(!res&&typeof ref==="string"&&ref.trim()){
   _pushSTIssue("missing_map_place",ref.trim(),`${callerTag}("${ref.trim()}") 无法解析经纬度！请使用账本 places 中的地名或传入 [lon, lat]`);
  }
  return res;
 }
 function _haversineKm(lon1,lat1,lon2,lat2){
  const R=6371,toR=Math.PI/180;
  const dLat=(lat2-lat1)*toR,dLon=(lon2-lon1)*toR;
  const a=Math.sin(dLat/2)**2+Math.cos(lat1*toR)*Math.cos(lat2*toR)*Math.sin(dLon/2)**2;
  return 2*R*Math.asin(Math.min(1,Math.sqrt(Math.max(0,a))));
 }
 function _boundsFromPlaces(list,aspect=2.8,minSpanLat=5.2){
  if(!Array.isArray(list)||!list.length)return null;
  const pts=list.map(r=>_resolveGeoPlace(r)).filter(Boolean);
  if(!pts.length)return null;
  let lo0=Infinity,la0=Infinity,lo1=-Infinity,la1=-Infinity;
  for(const p of pts){lo0=Math.min(lo0,p.lon);la0=Math.min(la0,p.lat);lo1=Math.max(lo1,p.lon);la1=Math.max(la1,p.lat);}
  const midLat=(la0+la1)*0.5,cosL=Math.max(0.35,Math.cos(midLat*Math.PI/180));
  let spanLat=Math.max(minSpanLat,(la1-la0)*1.65+1.4);
  let spanLon=Math.max(spanLat*aspect/cosL,(lo1-lo0)*1.55+2.2);
  spanLat=Math.max(spanLat,spanLon*cosL/aspect);
  const cLon=(lo0+lo1)*0.5,cLat=(la0+la1)*0.5+spanLat*0.04;
  return [cLon-spanLon*0.5,cLat-spanLat*0.5,cLon+spanLon*0.5,cLat+spanLat*0.5];
 }

 const _MAP_FACTION_HEX={
  qin:"#b8332c",han:"#7d558a",zhao:"#366399",wei:"#b58536",
  chu:"#1f7a82",yan:"#4a708c",qi:"#2a855e",
  cao_wei:"#366399",shu_han:"#b84830",sun_wu:"#248268",
 };
 const _MAP_OWNER_HEX={
  qin:"#b8332c",coral:"#b8332c",red:"#b8332c",crimson:"#b8332c",
  sun:"#c99336",gold:"#c99336",blue:"#366399",teal:"#1f7a82",
 };
 function _mapPigment(idKey,optColor){
  const k=typeof idKey==="string"?idKey.trim().toLowerCase():"";
  const cStr=typeof optColor==="string"?optColor.trim().toLowerCase():"";
  if(k&&_MAP_FACTION_HEX[k]&&(!cStr||cStr==="auto"||(cStr==="blue"&&k!=="zhao"&&k!=="cao_wei")))return _MAP_FACTION_HEX[k];
  if(cStr&&_MAP_OWNER_HEX[cStr])return _MAP_OWNER_HEX[cStr];
  return col(optColor||"blue");
 }
 function _mapOwnerPigment(optColor){
  const cStr=typeof optColor==="string"?optColor.trim().toLowerCase():"";
  if(cStr&&_MAP_OWNER_HEX[cStr])return _MAP_OWNER_HEX[cStr];
  if(cStr&&_MAP_FACTION_HEX[cStr])return _MAP_FACTION_HEX[cStr];
  return col(optColor||"coral");
 }

 function map(c,boxIn,o={}){
  const isFull=o.fullBleed===true||boxIn==="full"||(Array.isArray(boxIn)&&boxIn[0]<=16&&boxIn[2]>=1264);
  const box=isFull?[0,128,1280,554]:normBox(boxIn||[64,142,1216,538]);
  if(!Array.isArray(box)||box.length!==4||!box.every(Number.isFinite))return null;
  const [x0,y0,x1,y1]=box,bw=x1-x0,bh=y1-y0;
  if(bw<40||bh<40)return null;
  const atlas=window.__GEO_ATLAS||{};
  const presets=atlas.presets||{};
  const presetName=String(o.preset||"china_central").trim().toLowerCase();
  const preset=presets[presetName]||presets.china_central||{bounds:[101.2,25.4,123.4,42.4],detail:"asia_eu"};
  const viewAspect=Math.max(1.2,bw/Math.max(1,bh));
  let bnd=(Array.isArray(o.bounds)&&o.bounds.length===4&&o.bounds.every(Number.isFinite))?o.bounds.slice():preset.bounds.slice();
  if(Array.isArray(o.fitPlaces)&&o.fitPlaces.length){
   const fb=_boundsFromPlaces(o.fitPlaces,viewAspect,o.minSpanLat??5.4);
   if(fb)bnd=fb;
  }
  if(o.camera){
   const cFrom=Array.isArray(o.camera.fromPlaces)?_boundsFromPlaces(o.camera.fromPlaces,viewAspect,o.minSpanLat??6.0):(Array.isArray(o.camera.from)&&o.camera.from.length===4?o.camera.from:null);
   const cTo=Array.isArray(o.camera.toPlaces)?_boundsFromPlaces(o.camera.toPlaces,viewAspect,o.minSpanLat??4.6):(Array.isArray(o.camera.to)&&o.camera.to.length===4?o.camera.to:null);
   if(cFrom&&cTo){
    const cp=clamp(o.camera.progress??0,0,1);
    bnd=[0,1,2,3].map(i=>lerp(cFrom[i],cTo[i],cp));
   }else if(cFrom){bnd=cFrom.slice();}
   else if(cTo){bnd=cTo.slice();}
  }
  frameMapDrawn=true;
  const [lonMin,latMin,lonMax,latMax]=bnd;
  const midLat=(latMin+latMax)*0.5;
  const cosLat=Math.max(0.35,Math.cos(midLat*Math.PI/180));
  const dataW=Math.max(1e-3,(lonMax-lonMin)*cosLat);
  const dataH=Math.max(1e-3,latMax-latMin);
  const pad=isFull?8:(o.pad??8);
  const iw=Math.max(20,bw-pad*2),ih=Math.max(20,bh-(isFull?36:pad*2));
  const scale=Math.min(iw/dataW,ih/dataH);
  const drawnW=dataW*scale,drawnH=dataH*scale;
  const ox=x0+pad+(iw-drawnW)*0.5,oy=y0+(isFull?18:pad)+(ih-drawnH)*0.5;
  const proj=(lon,lat)=>[ox+(lon-lonMin)*cosLat*scale,oy+(latMax-lat)*scale];
  const project=(a,b)=>{
   if(typeof a==="number"&&typeof b==="number")return proj(a,b);
   const p=_resolveGeoPlace(a);
   return p?proj(p.lon,p.lat):null;
  };
  const dark=standard.theme==="dark";
  const rad=isFull?0:(o.radius??14);
  const innerBox=isFull?[52,144,1228,534]:[x0+10,y0+10,x1-10,y1-10];
  const useGlobal=(preset.detail==="global")||((lonMax-lonMin)>135)||(lonMin<-18)||(lonMax>146)||(latMin<8);
  const landRings=(useGlobal?atlas.land_global:atlas.land_asia_eu)||atlas.land_global||[];

  const clipFrame=()=>{if(isFull){c.beginPath();c.rect(x0,y0,bw,bh);c.clip();}else{rr(c,x0,y0,bw,bh,rad);c.clip();}};
  const traceLandPath=()=>{
   c.beginPath();
   for(const ring of landRings){
    if(!Array.isArray(ring)||ring.length<3)continue;
    for(let i=0;i<ring.length;i++){
     const [px,py]=proj(ring[i][0],ring[i][1]);
     if(i===0)c.moveTo(px,py);else c.lineTo(px,py);
    }
    c.closePath();
   }
  };
  const drawRiversPass=(alphaScale=1)=>{
   if(o.rivers===false)return;
   c.save();c.lineCap="round";c.lineJoin="round";
   for(const rv of (atlas.rivers||[])){
    const pts=(rv.pts||[]).map(p=>proj(p[0],p[1]));
    if(pts.length<2)continue;
    const wBase=Math.max(1.2,(rv.w||1.5)*(scale>14?1.22:0.95));
    // Soft luminous river aura
    c.strokeStyle=dark?`rgba(72,174,238,${0.22*alphaScale})`:`rgba(44,122,188,${0.20*alphaScale})`;
    c.lineWidth=wBase+3.2;
    c.beginPath();for(let i=0;i<pts.length;i++){if(i===0)c.moveTo(pts[i][0],pts[i][1]);else c.lineTo(pts[i][0],pts[i][1]);}
    c.stroke();
    // Crisp river core
    c.strokeStyle=dark?`rgba(128,212,255,${0.72*alphaScale})`:`rgba(40,118,184,${0.74*alphaScale})`;
    c.lineWidth=wBase;
    c.beginPath();for(let i=0;i<pts.length;i++){if(i===0)c.moveTo(pts[i][0],pts[i][1]);else c.lineTo(pts[i][0],pts[i][1]);}
    c.stroke();
   }
   c.restore();
  };
  const drawCinemaVignette=()=>{
   if(!isFull)return;
   const bg=standard.palette.paper||"#07101b";
   const tg=c.createLinearGradient(0,y0,0,y0+24);
   tg.addColorStop(0,bg);tg.addColorStop(1,"rgba(7,16,27,0)");
   c.fillStyle=tg;c.fillRect(x0,y0,bw,24);
   const bgd=c.createLinearGradient(0,y1-28,0,y1);
   bgd.addColorStop(0,"rgba(7,16,27,0)");bgd.addColorStop(1,bg);
   c.fillStyle=bgd;c.fillRect(x0,y1-28,bw,28);
   const lg=c.createLinearGradient(x0,0,x0+48,0);
   lg.addColorStop(0,"rgba(7,16,27,0.62)");lg.addColorStop(1,"rgba(7,16,27,0)");
   c.fillStyle=lg;c.fillRect(x0,y0,48,bh);
   const rg=c.createLinearGradient(x1-48,0,x1,0);
   rg.addColorStop(0,"rgba(7,16,27,0)");rg.addColorStop(1,"rgba(7,16,27,0.62)");
   c.fillStyle=rg;c.fillRect(x1-48,y0,48,bh);
  };

  c.save();
  inkOff++;
  try{
   // 1. Deep cartographic ocean backdrop
   c.save();clipFrame();
   const og=c.createRadialGradient(x0+bw*0.48,y0+bh*0.48,bw*0.08,x0+bw*0.5,y0+bh*0.5,bw*0.72);
   if(dark){og.addColorStop(0,"#102438");og.addColorStop(0.65,"#0a1726");og.addColorStop(1,"#060e18");}
   else{og.addColorStop(0,"#e3eef4");og.addColorStop(1,"#c7dae6");}
   c.fillStyle=og;c.fillRect(x0,y0,bw,bh);

   // 2. Subtle cartographic graticule
   if(o.graticule!==false){
    const step=dataW>90?20:dataW>35?10:5;
    c.strokeStyle=dark?"rgba(156,194,228,0.065)":"rgba(42,72,98,0.085)";
    c.lineWidth=0.75;
    for(let lo=Math.ceil(lonMin/step)*step;lo<=lonMax;lo+=step){
     const [px]=proj(lo,midLat);
     c.beginPath();c.moveTo(px,y0);c.lineTo(px,y1);c.stroke();
    }
    for(let la=Math.ceil(latMin/step)*step;la<=latMax;la+=step){
     const [,py]=proj(lonMin,la);
     c.beginPath();c.moveTo(x0,py);c.lineTo(x1,py);c.stroke();
    }
   }

   // 3. Natural Earth land polygons with glowing continental-shelf halo
   c.save();
   c.shadowColor=dark?"rgba(74,164,224,0.28)":"rgba(46,94,132,0.22)";
   c.shadowBlur=18;
   traceLandPath();
   const lgLand=c.createLinearGradient(x0,y0,x1,y1);
   if(dark){lgLand.addColorStop(0,"#24313f");lgLand.addColorStop(0.5,"#1c2734");lgLand.addColorStop(1,"#16202c");}
   else{lgLand.addColorStop(0,"#f2e9d6");lgLand.addColorStop(1,"#e4d7be");}
   c.fillStyle=lgLand;c.fill();
   c.restore();

   // 4. Shaded topographic elevation relief (fast multi-pass soft layers, zero CPU blur overhead!)
   c.save();traceLandPath();c.clip();
   for(const rz of (atlas.relief||[])){
    const rpts=(rz.pts||[]).map(p=>proj(p[0],p[1]));
    if(rpts.length<3)continue;
    const lv=rz.level||1;
    const cxR=rpts.reduce((s,p)=>s+p[0],0)/rpts.length;
    const cyR=rpts.reduce((s,p)=>s+p[1],0)/rpts.length;
    const baseFill=dark
     ? (lv>=3?"rgba(176,144,104,0.11)":lv===2?"rgba(156,128,94,0.085)":"rgba(138,118,90,0.06)")
     : (lv>=3?"rgba(148,112,72,0.12)":lv===2?"rgba(162,130,88,0.09)":"rgba(166,142,104,0.06)");
    for(const sc of [1.14,1.0,0.82]){
     c.beginPath();
     for(let i=0;i<rpts.length;i++){
      const rx=cxR+(rpts[i][0]-cxR)*sc,ry=cyR+(rpts[i][1]-cyR)*sc;
      if(i===0)c.moveTo(rx,ry);else c.lineTo(rx,ry);
     }
     c.closePath();c.fillStyle=baseFill;c.fill();
    }
   }
   c.restore();

   // Crisp coastline highlight
   traceLandPath();
   c.strokeStyle=dark?"rgba(172,212,244,0.44)":"rgba(96,82,62,0.48)";
   c.lineWidth=1.25;c.stroke();

   // 5. Lakes
   for(const lk of (atlas.lakes||[])){
    if(!Array.isArray(lk)||lk.length<3)continue;
    c.beginPath();
    for(let i=0;i<lk.length;i++){
     const [px,py]=proj(lk[i][0],lk[i][1]);
     if(i===0)c.moveTo(px,py);else c.lineTo(px,py);
    }
    c.closePath();
    c.fillStyle=dark?"#0c1a2c":"#c8dce9";c.fill();
   }

   // 6. Sculpted mountain ridge chevrons (shaded left/right slopes!)
   if(o.mountains!==false){
    for(const mt of (atlas.mountains||[])){
     const pts=(mt.pts||[]).map(p=>proj(p[0],p[1]));
     if(pts.length<2)continue;
     for(let i=0;i<pts.length-1;i++){
      const [ax,ay]=pts[i],[bx,by]=pts[i+1];
      const seg=Math.hypot(bx-ax,by-ay);
      if(seg<6)continue;
      const steps=Math.max(1,Math.floor(seg/15));
      for(let k=0;k<steps;k++){
       const f=(k+0.5)/steps,mx=lerp(ax,bx,f),my=lerp(ay,by,f);
       c.fillStyle=dark?"rgba(218,194,152,0.18)":"rgba(112,88,60,0.20)";
       c.beginPath();c.moveTo(mx-6,my+4);c.lineTo(mx,my-5);c.lineTo(mx+6,my+4);c.closePath();c.fill();
       c.strokeStyle=dark?"rgba(232,208,166,0.34)":"rgba(104,80,52,0.38)";c.lineWidth=1.05;
       c.beginPath();c.moveTo(mx-6,my+4);c.lineTo(mx,my-5);c.lineTo(mx+6,my+4);c.stroke();
      }
     }
    }
   }

   // 7. Major luminous rivers + subtle regional cartographic watermarks (黄河/长江/淮河/秦岭/大别山)
   drawRiversPass(0.95);
   if(o.showGeoNames!==false&&!suppressText&&dataW<=38){
    c.save();
    c.font=`italic 500 14px ${FONTS.sans}`;
    c.textAlign="center";c.textBaseline="middle";
    const drawnGeo=new Set();
    const majorRivers=new Set(["黄河","长江","淮河","渭河","汉水","尼罗河","多瑙河","莱茵河","恒河"]);
    for(const rv of (atlas.rivers||[])){
     if(!majorRivers.has(rv.name)||drawnGeo.has(rv.name))continue;
     const pts=(rv.pts||[]).map(p=>proj(p[0],p[1])).filter(p=>p[0]>=innerBox[0]+90&&p[0]<=innerBox[2]-90&&p[1]>=innerBox[1]+68&&p[1]<=innerBox[3]-48);
     if(pts.length<2)continue;
     const mid=pts[Math.floor(pts.length*0.55)];
     c.fillStyle=dark?"rgba(128,212,255,0.42)":"rgba(34,104,166,0.48)";
     c.fillText(rv.name,mid[0],mid[1]-10);
     drawnGeo.add(rv.name);
    }
    if(o.mountains!==false){
     for(const mt of (atlas.mountains||[])){
      if(!mt.name||drawnGeo.has(mt.name))continue;
      const pts=(mt.pts||[]).map(p=>proj(p[0],p[1])).filter(p=>p[0]>=innerBox[0]+90&&p[0]<=innerBox[2]-90&&p[1]>=innerBox[1]+68&&p[1]<=innerBox[3]-48);
      if(pts.length<2)continue;
      const mid=pts[Math.floor(pts.length*0.5)];
      c.fillStyle=dark?"rgba(228,204,162,0.44)":"rgba(116,88,54,0.48)";
      c.fillText(mt.name,mid[0],mid[1]+13);
      drawnGeo.add(mt.name);
     }
    }
    c.restore();
   }else if(o.showGeoNames!==false&&!suppressText&&dataW>38){
    // Subtle global ocean & continental landmark watermarks (古今中外全球视角地理锚点)
    c.save();
    c.font=`italic 600 15px ${FONTS.sans}`;
    c.textAlign="center";c.textBaseline="middle";
    const oceanTags=[
     ["大 西 洋",-38,24],["印 度 洋",76,-6],["太 平 洋",152,18],["太 平 洋",-135,10],
     ["地 中 海",18,35.5],["安第斯山",-72,-18],
    ];
    for(const [oname,olo,ola] of oceanTags){
     const [oxW,oyW]=proj(olo,ola);
     if(oxW<innerBox[0]+120||oxW>innerBox[2]-120||oyW<innerBox[1]+72||oyW>innerBox[3]-52)continue;
     c.fillStyle=oname==="安第斯山"?(dark?"rgba(228,204,162,0.36)":"rgba(116,88,54,0.40)"):(dark?"rgba(128,196,242,0.26)":"rgba(42,96,142,0.30)");
     c.fillText(oname,oxW,oyW);
    }
    c.restore();
   }
   drawCinemaVignette();
   c.restore();

   if(!isFull){
    rr(c,x0,y0,bw,bh,rad);
    c.strokeStyle=dark?"rgba(164,202,236,0.28)":"rgba(72,88,104,0.32)";
    c.lineWidth=1.4;c.stroke();
   }
  }finally{inkOff--;}
  c.restore();

  if(isFull)stageUsedCamera=true;
  if(tracking)ink.push(isFull?[70,148,1210,534]:box);
  if(measuringStageFit)stageMeasureBoxes.push(isFull?[70,148,1210,534]:box);

  // Track placed boxes inside this map so M.city / M.journey / M.spread labels avoid yearBadge & each other!
  const placedMapBoxes=[];
  const _mapOverlapArea=(a,b)=>{
   const iw=Math.min(a[2],b[2])-Math.max(a[0],b[0]);
   const ih=Math.min(a[3],b[3])-Math.max(a[1],b[1]);
   return (iw>0&&ih>0)?iw*ih:0;
  };
  const _mapBestPlacement=(px,py,txt,prefSide,fsz=18)=>{
   c.save();c.font=`600 ${fsz}px ${FONTS.sans}`;const tw=c.measureText(String(txt)).width+22;c.restore();
   const th=fsz+12;
   const pref=prefSide||"right";
   const cands=[
    {side:pref,dx:0,dy:0,lead:false},
    {side:"right",dx:0,dy:0,lead:false},
    {side:"left",dx:0,dy:0,lead:false},
    {side:"above",dx:0,dy:0,lead:false},
    {side:"below",dx:0,dy:0,lead:false},
    {side:"right",dx:18,dy:-26,lead:true},
    {side:"right",dx:18,dy:26,lead:true},
    {side:"left",dx:-18,dy:-26,lead:true},
    {side:"left",dx:-18,dy:26,lead:true},
    {side:"above",dx:0,dy:-30,lead:true},
    {side:"below",dx:0,dy:30,lead:true},
    {side:"right",dx:44,dy:-44,lead:true},
    {side:"left",dx:-44,dy:-44,lead:true},
    {side:"right",dx:44,dy:44,lead:true},
    {side:"left",dx:-44,dy:44,lead:true},
   ];
   const rectFor=cand=>{
    const ax=px+cand.dx,ay=py+cand.dy;
    if(cand.side==="left")return [ax-14-tw,ay-th/2,ax-14,ay+th/2];
    if(cand.side==="above")return [ax-tw/2,ay-16-th,ax+tw/2,ay-16];
    if(cand.side==="below")return [ax-tw/2,ay+16,ax+tw/2,ay+16+th];
    return [ax+14,ay-th/2,ax+14+tw,ay+th/2];
   };
   let best=null,bestScore=Infinity,bestRect=null,bestHit=null;
   for(const cand of cands){
    const r=rectFor(cand);
    const outX=Math.max(0,innerBox[0]-r[0])+Math.max(0,r[2]-innerBox[2]);
    const outY=Math.max(0,innerBox[1]-r[1])+Math.max(0,r[3]-innerBox[3]);
    let ov=0,hitLbl=null;
    for(const pb of placedMapBoxes){
     const padPb=[pb.box[0]-6,pb.box[1]-4,pb.box[2]+6,pb.box[3]+4];
     const a=_mapOverlapArea(r,padPb);
     if(a>0){ov+=a;if(!hitLbl)hitLbl=pb.text;}
    }
    const score=ov*10+(outX+outY)*250+(cand.lead?120:0);
    if(ov===0&&outX===0&&outY===0){
     placedMapBoxes.push({box:r,text:String(txt).slice(0,20)});
     return {cand,rect:r,overlap:0,hit:null};
    }
    if(score<bestScore){bestScore=score;best=cand;bestRect=r;bestHit=hitLbl;}
   }
   placedMapBoxes.push({box:bestRect,text:String(txt).slice(0,20)});
   let realOv=0;
   for(let i=0;i<placedMapBoxes.length-1;i++){
    const a=_mapOverlapArea(bestRect,placedMapBoxes[i].box);
    if(a>realOv)realOv=a;
   }
   if(realOv>=80){
    _pushSTIssue("map_label_overlap",`${String(txt).slice(0,18)} / ${bestHit||"map"}`,`地图标注"${String(txt).slice(0,18)}"与"${bestHit||"邻近标注"}"互相挤压重叠(${Math.round(realOv)}px²)！同屏地图标注请克制在 ≤4 处或放大 fitPlaces 视野`);
   }
   return {cand:best,rect:bestRect,overlap:realOv,hit:bestHit};
  };
  const _drawMapLabel=(px,py,txt,prefSide,fsz,color)=>{
   const placed=_mapBestPlacement(px,py,txt,prefSide,fsz);
   const ax=px+placed.cand.dx,ay=py+placed.cand.dy;
   if(placed.cand.lead){
    c.save();inkOff++;
    try{
     c.strokeStyle=tint(color,0.65);c.lineWidth=1.2;c.setLineDash([3,3]);
     c.beginPath();c.moveTo(px,py);c.lineTo(ax,ay);c.stroke();c.setLineDash([]);
    }finally{inkOff--;}
    c.restore();
   }
   label(c,String(txt),ax,ay,{size:fsz,color,side:placed.cand.side,within:innerBox,pill:true,leader:false});
   if(labels.length)labels[labels.length-1].role="map_watermark";
  };

  // Documentary Era Seal / Year Badge (top-left inside safe zone)
  const drawYearBadge=(yrText,subText)=>{
   if(!yrText)return;
   const yStr=String(yrText),sStr=subText?String(subText):"";
   c.save();
   c.font=`700 20px ${FONTS.sans}`;const w1=c.measureText(yStr).width;
   c.font=`500 18px ${FONTS.sans}`;const w2=sStr?c.measureText(sStr).width:0;
   c.restore();
   const pw=Math.min(bw-48,Math.max(w1,w2)+34),ph=sStr?58:36;
   const bx=isFull?54:(x0+14),by=isFull?152:(y0+12);
   const ybDev=deviceBox(c,bx,by,bx+pw,by+ph);
   placedMapBoxes.push({box:[bx-4,by-4,bx+pw+8,by+ph+8],text:yStr.slice(0,20)});
   stageBoxes.push({kind:"year_badge",id:"year_badge_"+(++cardSeq),label:yStr.slice(0,24),box:ybDev,alpha:c.globalAlpha});
   c.save();inkOff++;
   try{
    rr(c,bx,by,pw,ph,9);
    c.fillStyle=suppressText?standard.palette.paper:(dark?"rgba(9,15,26,0.88)":"rgba(255,252,245,0.94)");
    c.fill();
    if(!suppressText){
     c.fillStyle=col("sun");rr(c,bx,by,4.5,ph,2);c.fill();
     c.strokeStyle=tint(col("sun"),0.52);c.lineWidth=1.2;rr(c,bx,by,pw,ph,9);c.stroke();
    }
   }finally{inkOff--;}
   noAvoid=true;
   try{
    text(c,yStr,bx+16,by+(sStr?19:18),20,col("sun"),"left","sans",700);
    if(labels.length)labels[labels.length-1].role="map_watermark";
    if(sStr){
     text(c,sStr,bx+16,by+42,18,standard.palette.ink,"left","sans",500);
     if(labels.length)labels[labels.length-1].role="map_watermark";
    }
   }finally{noAvoid=false;}
   c.restore();
  };
  const autoYr=o.year==="auto"?(payload&&payload.shot&&payload.shot.time_window&&payload.shot.time_window.label||""):o.year;
  if(autoYr)drawYearBadge(autoYr,o.eraSub||o.sub||"");

  const api={
   box,innerBox,bounds:bnd,project,isFullBleed:isFull,
   render(){return api;},
   yearBadge:drawYearBadge,
   overlayRivers(alpha=0.85){
    c.save();inkOff++;
    try{clipFrame();drawRiversPass(alpha);drawCinemaVignette();}finally{inkOff--;}
    c.restore();
   },
   territory(idOrPts,to={}){
    const presetsT=atlas.territories||{};
    let polyPts=null,defName="",defLabelAt=null,idKey="";
    if(typeof idOrPts==="string"){
     idKey=idOrPts.trim().toLowerCase();
     const tRec=presetsT[idKey];
     if(!tRec)return null;
     polyPts=tRec.pts;defName=tRec.name||idOrPts;defLabelAt=tRec.label_at||null;
    }else if(Array.isArray(idOrPts)&&idOrPts.length>=3){
     polyPts=idOrPts;
    }
    if(!polyPts||polyPts.length<3)return null;
    const screenPts=polyPts.map(p=>proj(p[0],p[1]));
    const ap=clamp(to.annexProgress??0,0,1);
    const baseHex=_mapPigment(idKey,to.color);
    const ownHex=to.ownerColor?_mapOwnerPigment(to.ownerColor):baseHex;
    const isAnnexed=Boolean(to.ownerColor)&&ap>=0.98;
    const isUnifiedSelf=Boolean(to.unified);
    const fillAlpha=clamp(to.fill??(dark?0.48:0.38),0.06,0.88);
    const prog=clamp(to.progress??1,0,1);
    if(prog<=0.01)return null;
    frameMapElements++;

    c.save();inkOff++;
    try{
     clipFrame();
     // Clip strictly to Natural Earth 50m coastline so territories hug real shores pixel-for-pixel!
     traceLandPath();c.clip();

     c.beginPath();
     for(let i=0;i<screenPts.length;i++){
      if(i===0)c.moveTo(screenPts[i][0],screenPts[i][1]);else c.lineTo(screenPts[i][0],screenPts[i][1]);
     }
     c.closePath();

     if(isAnnexed){
      // Seamless empire dissolve: identical fill + anti-seam matching stroke melts adjacent conquered states into ONE!
      c.fillStyle=tint(ownHex,Math.min(0.60,fillAlpha+0.08)*prog);
      c.fill();
      c.strokeStyle=tint(ownHex,Math.min(0.55,fillAlpha+0.05)*prog);
      c.lineWidth=1.8;c.stroke();
     }else{
      c.fillStyle=tint(baseHex,fillAlpha*prog*(1-ap*0.55));
      c.fill();
      if(ap>0.01&&to.ownerColor){
       // Radial frontline conquest wave expanding from invading origin pass!
       c.save();c.clip();
       const originPt=to.origin?project(to.origin):proj(110.5,34.6);
       const oxW=originPt?originPt[0]:screenPts[0][0],oyW=originPt?originPt[1]:screenPts[0][1];
       let minD=Infinity,maxD=0;
       for(const sp of screenPts){const d=Math.hypot(sp[0]-oxW,sp[1]-oyW);if(d<minD)minD=d;if(d>maxD)maxD=d;}
       const radCur=lerp(Math.max(6,minD-4),maxD+14,ap);
       c.beginPath();c.arc(oxW,oyW,radCur,0,Math.PI*2);
       c.fillStyle=tint(ownHex,Math.min(0.60,fillAlpha+0.10)*prog);c.fill();
       // Blazing molten gold-crimson conquest frontline edge
       c.strokeStyle="rgba(252,208,108,0.88)";c.lineWidth=3.0;
       c.shadowColor="rgba(248,142,68,0.85)";c.shadowBlur=10;
       c.stroke();
       c.restore();
      }
      // Clean hand-inked border (softened for unified empire)
      if(isUnifiedSelf){
       c.strokeStyle=tint(baseHex,Math.min(0.55,fillAlpha+0.05)*prog);
       c.lineWidth=1.6;c.stroke();
      }else{
       c.strokeStyle=dark?"rgba(9,16,28,0.68)":"rgba(58,48,36,0.52)";
       c.lineWidth=to.width??1.8;c.stroke();
       c.strokeStyle=tint(ap>=0.5?ownHex:baseHex,clamp((to.border??0.72)*prog,0,1));
       c.lineWidth=1.0;if(to.dash)c.setLineDash(to.dash);c.stroke();c.setLineDash([]);
      }
     }

     // Re-glaze rivers right through this territory so Yellow/Yangtze/Wei/Huai always gleam on top!
     c.save();c.clip();
     drawRiversPass(0.62);
     c.restore();
    }finally{inkOff--;}
    c.restore();

    // Grand borderless serif editorial territory name (auto-fades on annexation!)
    const lblText=to.label!==undefined?to.label:(to.showLabel===false?"":(ap>0.55?"":defName));
    if(lblText&&prog>=0.55&&ap<=0.62){
     let lx,ly;
     if(Array.isArray(to.labelAt)&&to.labelAt.length===2){[lx,ly]=proj(to.labelAt[0],to.labelAt[1]);}
     else if(defLabelAt){[lx,ly]=proj(defLabelAt[0],defLabelAt[1]);}
     else{lx=screenPts.reduce((s,p)=>s+p[0],0)/screenPts.length;ly=screenPts.reduce((s,p)=>s+p[1],0)/screenPts.length;}
     if(lx>=innerBox[0]+14&&lx<=innerBox[2]-14&&ly>=innerBox[1]+14&&ly<=innerBox[3]-14){
      const lsz=Math.max(20,to.labelSize??(isFull?26:22));
      c.save();
      if(suppressText){
       inkOff++;
       try{
        c.font=`700 ${lsz}px ${FONTS.sans}`;const tw=c.measureText(String(lblText)).width;
        rr(c,lx-tw/2-6,ly-lsz/2-3,tw+12,lsz+6,5);c.fillStyle=standard.palette.paper;c.fill();
       }finally{inkOff--;}
      }else{
       c.shadowColor="rgba(4,9,16,0.92)";c.shadowBlur=10;c.shadowOffsetY=1.5;
      }
      noAvoid=true;
      try{
       text(c,String(lblText),lx,ly,lsz,dark?"#f4efe4":"#1f2b3a","center","sans",700);
       if(labels.length)labels[labels.length-1].role="map_watermark";
      }finally{noAvoid=false;}
      c.restore();
     }
    }
    return {points:screenPts};
   },
   route(pointsIn,ro={}){
    if(!Array.isArray(pointsIn)||pointsIn.length<2)return null;
    const infos=pointsIn.map(p=>_resolveGeoPlaceStrict(p,"M.route"));
    const pts=infos.filter(Boolean).map(p=>proj(p.lon,p.lat));
    if(pts.length<2)return null;
    const prog=clamp(ro.progress??1,0,1);
    if(prog<=0.01)return null;
    frameMapElements++;
    const dense=[];
    if(pts.length===2){
     const [a,b]=pts,dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy);
     const bend=(ro.curve??0.18)*len;
     const mx=(a[0]+b[0])*0.5-dy/Math.max(1,len)*bend;
     const my=(a[1]+b[1])*0.5+dx/Math.max(1,len)*bend;
     const N=44;
     for(let i=0;i<=N;i++){
      const u=i/N,v=1-u;
      dense.push([v*v*a[0]+2*v*u*mx+u*u*b[0],v*v*a[1]+2*v*u*my+u*u*b[1]]);
     }
    }else{
     const N=22;
     for(let s=0;s<pts.length-1;s++){
      const p0=pts[Math.max(0,s-1)],p1=pts[s],p2=pts[s+1],p3=pts[Math.min(pts.length-1,s+2)];
      for(let i=(s===0?0:1);i<=N;i++){
       const u=i/N,u2=u*u,u3=u2*u;
       const x=0.5*((2*p1[0])+(-p0[0]+p2[0])*u+(2*p0[0]-5*p1[0]+4*p2[0]-p3[0])*u2+(-p0[0]+3*p1[0]-3*p2[0]+p3[0])*u3);
       const y=0.5*((2*p1[1])+(-p0[1]+p2[1])*u+(2*p0[1]-5*p1[1]+4*p2[1]-p3[1])*u2+(-p0[1]+3*p1[1]-3*p2[1]+p3[1])*u3);
       dense.push([x,y]);
      }
     }
    }
    const maxIdx=Math.max(2,Math.min(dense.length-1,Math.floor((dense.length-1)*prog)));
    const active=dense.slice(0,maxIdx+1);
    const rc=col(ro.color||"sun");
    const isWar=ro.style!=="dashed"&&ro.style!=="supply"&&ro.style!=="alliance"&&!ro.dash;

    c.save();inkOff++;
    try{
     clipFrame();
     if(isWar&&active.length>=3){
      // Epic tapered war-ribbon campaign arrow (Kings & Generals / Bilibili documentary style!)
      const tip=active[active.length-1];
      const preTip=active[Math.max(0,active.length-3)];
      const tipAng=Math.atan2(tip[1]-preTip[1],tip[0]-preTip[0]);
      const baseHalf=Math.max(2.2,(ro.width??4.0)*0.55);
      const neckHalf=Math.max(5.5,(ro.width??4.0)*1.65);
      const headLen=Math.max(15,neckHalf*2.8);
      const headWing=Math.max(11,neckHalf*1.95);
      // Trim shaft slightly before spearhead base
      let neckIdx=active.length-1;
      for(let k=active.length-1;k>=1;k--){
       if(Math.hypot(tip[0]-active[k][0],tip[1]-active[k][1])>=headLen*0.72){neckIdx=k;break;}
      }
      const leftSide=[],rightSide=[];
      for(let i=0;i<=neckIdx;i++){
       const pPrev=active[Math.max(0,i-1)],pNext=active[Math.min(active.length-1,i+1)];
       const dx=pNext[0]-pPrev[0],dy=pNext[1]-pPrev[1],dl=Math.max(1e-3,Math.hypot(dx,dy));
       const nx=-dy/dl,ny=dx/dl;
       const f=neckIdx>0?i/neckIdx:1;
       const hw=lerp(baseHalf,neckHalf,Math.pow(f,0.75));
       leftSide.push([active[i][0]+nx*hw,active[i][1]+ny*hw]);
       rightSide.push([active[i][0]-nx*hw,active[i][1]-ny*hw]);
      }
      const nxT=-Math.sin(tipAng),nyT=Math.cos(tipAng);
      const baseTipX=tip[0]-Math.cos(tipAng)*headLen,baseTipY=tip[1]-Math.sin(tipAng)*headLen;
      const buildRibbonPath=()=>{
       c.beginPath();
       c.moveTo(leftSide[0][0],leftSide[0][1]);
       for(let i=1;i<leftSide.length;i++)c.lineTo(leftSide[i][0],leftSide[i][1]);
       c.lineTo(baseTipX+nxT*headWing,baseTipY+nyT*headWing);
       c.lineTo(tip[0],tip[1]);
       c.lineTo(baseTipX-nxT*headWing,baseTipY-nyT*headWing);
       for(let i=rightSide.length-1;i>=0;i--)c.lineTo(rightSide[i][0],rightSide[i][1]);
       c.closePath();
      };
      // Ground drop shadow for dramatic 3D lift
      c.save();c.shadowColor="rgba(0,0,0,0.68)";c.shadowBlur=12;c.shadowOffsetY=4;
      buildRibbonPath();
      const rg=c.createLinearGradient(active[0][0],active[0][1],tip[0],tip[1]);
      rg.addColorStop(0,tint(rc,0.42));
      rg.addColorStop(0.55,tint(rc,0.88));
      rg.addColorStop(1,"#fde293");
      c.fillStyle=rg;c.fill();
      c.restore();

      // Animated marching chevron ticks clipped inside shaft (100% deterministic from currentT!)
      c.save();buildRibbonPath();c.clip();
      const phase=(currentT*1.6)%1;
      c.strokeStyle="rgba(255,248,220,0.42)";c.lineWidth=1.8;
      for(let i=2;i<neckIdx-1;i+=4){
       const fi=Math.min(neckIdx-1,Math.floor(i+phase*4));
       const pA=active[fi],pB=active[Math.min(active.length-1,fi+1)];
       const ang=Math.atan2(pB[1]-pA[1],pB[0]-pA[0]);
       const cw=lerp(baseHalf,neckHalf,fi/Math.max(1,neckIdx))*0.85;
       c.beginPath();
       c.moveTo(pA[0]-Math.cos(ang-0.7)*cw,pA[1]-Math.sin(ang-0.7)*cw);
       c.lineTo(pA[0]+Math.cos(ang)*cw*0.4,pA[1]+Math.sin(ang)*cw*0.4);
       c.lineTo(pA[0]-Math.cos(ang+0.7)*cw,pA[1]-Math.sin(ang+0.7)*cw);
       c.stroke();
      }
      c.restore();

      // Burnished gold outline
      buildRibbonPath();
      c.strokeStyle="rgba(255,232,168,0.82)";c.lineWidth=1.2;c.stroke();
     }else{
      const rw=ro.width??2.8;
      if(ro.glow!==false){
       c.strokeStyle=tint(rc,0.28);c.lineWidth=rw+5;c.lineCap="round";c.lineJoin="round";
       c.beginPath();for(let i=0;i<active.length;i++){if(i===0)c.moveTo(active[i][0],active[i][1]);else c.lineTo(active[i][0],active[i][1]);}
       c.stroke();
      }
      c.strokeStyle=rc;c.lineWidth=rw;c.lineCap="round";c.lineJoin="round";
      c.setLineDash(ro.dash||[8,6]);
      c.beginPath();for(let i=0;i<active.length;i++){if(i===0)c.moveTo(active[i][0],active[i][1]);else c.lineTo(active[i][0],active[i][1]);}
      c.stroke();c.setLineDash([]);
      if(ro.arrow!==false&&active.length>=2){
       const tip=active[active.length-1],prev=active[Math.max(0,active.length-3)];
       const ang=Math.atan2(tip[1]-prev[1],tip[0]-prev[0]),hs=10+rw*0.8;
       c.fillStyle=rc;c.beginPath();c.moveTo(tip[0],tip[1]);
       c.lineTo(tip[0]-hs*Math.cos(ang-0.42),tip[1]-hs*Math.sin(ang-0.42));
       c.lineTo(tip[0]-hs*Math.cos(ang+0.42),tip[1]-hs*Math.sin(ang+0.42));
       c.closePath();c.fill();
      }
     }
    }finally{inkOff--;}
    c.restore();
    if(ro.label&&prog>=0.55){
     const mid=active[Math.floor(active.length*0.52)];
     _drawMapLabel(mid[0],mid[1],String(ro.label),ro.labelSide||"above",18,rc);
    }
    return {tip:active[active.length-1],points:dense};
   },
   journey(pointsIn,jo={}){
    // Documentary exile / expedition / trade-flow route with glowing trail, moving waypoint beacon & real km readout!
    if(!Array.isArray(pointsIn)||pointsIn.length<2)return null;
    const infos=pointsIn.map(p=>_resolveGeoPlaceStrict(p,"M.journey")).filter(Boolean);
    if(infos.length<2)return null;
    const pts=infos.map(p=>proj(p.lon,p.lat));
    const prog=clamp(jo.progress??1,0,1);
    if(prog<=0.01)return null;
    frameMapElements++;
    let totalKm=0;
    for(let i=0;i<infos.length-1;i++)totalKm+=_haversineKm(infos[i].lon,infos[i].lat,infos[i+1].lon,infos[i+1].lat);
    const dense=[];
    if(pts.length===2){
     const [a,b]=pts,dx=b[0]-a[0],dy=b[1]-a[1],len=Math.hypot(dx,dy);
     // Geodesic-curved arc: long trans-oceanic flights lift gently poleward like a true globe projection!
     const lonSpan=Math.abs(infos[1].lon-infos[0].lon);
     const autoCurve=lonSpan>35?(infos[0].lat+infos[1].lat>=0?-0.22:0.22):0.16;
     const bend=(jo.curve??autoCurve)*len;
     const mx=(a[0]+b[0])*0.5-dy/Math.max(1,len)*bend;
     const my=(a[1]+b[1])*0.5+dx/Math.max(1,len)*bend;
     const N=48;
     for(let i=0;i<=N;i++){const u=i/N,v=1-u;dense.push([v*v*a[0]+2*v*u*mx+u*u*b[0],v*v*a[1]+2*v*u*my+u*u*b[1]]);}
    }else{
     const N=24;
     for(let s=0;s<pts.length-1;s++){
      const p0=pts[Math.max(0,s-1)],p1=pts[s],p2=pts[s+1],p3=pts[Math.min(pts.length-1,s+2)];
      for(let i=(s===0?0:1);i<=N;i++){
       const u=i/N,u2=u*u,u3=u2*u;
       dense.push([
        0.5*((2*p1[0])+(-p0[0]+p2[0])*u+(2*p0[0]-5*p1[0]+4*p2[0]-p3[0])*u2+(-p0[0]+3*p1[0]-3*p2[0]+p3[0])*u3),
        0.5*((2*p1[1])+(-p0[1]+p2[1])*u+(2*p0[1]-5*p1[1]+4*p2[1]-p3[1])*u2+(-p0[1]+3*p1[1]-3*p2[1]+p3[1])*u3)
       ]);
      }
     }
    }
    const maxIdx=Math.max(2,Math.min(dense.length-1,Math.floor((dense.length-1)*prog)));
    const active=dense.slice(0,maxIdx+1);
    const tip=active[active.length-1];
    const rc=col(jo.color||"sun");
    c.save();inkOff++;
    try{
     clipFrame();
     // Faint full destination preview guide
     c.strokeStyle=tint(rc,0.20);c.lineWidth=2.0;c.setLineDash([5,7]);
     c.beginPath();for(let i=0;i<dense.length;i++){if(i===0)c.moveTo(dense[i][0],dense[i][1]);else c.lineTo(dense[i][0],dense[i][1]);}
     c.stroke();c.setLineDash([]);
     // Luminous traveled aura + crisp core line
     c.strokeStyle=tint(rc,0.34);c.lineWidth=9.5;c.lineCap="round";c.lineJoin="round";
     c.beginPath();for(let i=0;i<active.length;i++){if(i===0)c.moveTo(active[i][0],active[i][1]);else c.lineTo(active[i][0],active[i][1]);}
     c.stroke();
     c.strokeStyle=rc;c.lineWidth=3.8;
     c.beginPath();for(let i=0;i<active.length;i++){if(i===0)c.moveTo(active[i][0],active[i][1]);else c.lineTo(active[i][0],active[i][1]);}
     c.stroke();
     // Travelling beacon + pulsing concentric wave at exact head
     const pulse=(currentT*1.2)%1;
     c.strokeStyle=tint(rc,0.72*(1-pulse));c.lineWidth=2.0;
     c.beginPath();c.arc(tip[0],tip[1],8+16*pulse,0,Math.PI*2);c.stroke();
     c.fillStyle="#fff6dc";c.strokeStyle=rc;c.lineWidth=2.4;
     c.beginPath();c.arc(tip[0],tip[1],6.2,0,Math.PI*2);c.fill();c.stroke();
     // Subtle origin & destination milestone rings
     if(jo.markEnds!==false){
      c.strokeStyle=tint(rc,0.55);c.lineWidth=1.8;
      c.beginPath();c.arc(pts[0][0],pts[0][1],11,0,Math.PI*2);c.stroke();
      if(prog>=0.95){
       const endPt=pts[pts.length-1];
       c.beginPath();c.arc(endPt[0],endPt[1],13,0,Math.PI*2);c.stroke();
      }
     }
    }finally{inkOff--;}
    c.restore();
    const kmRounded=Math.max(10,Math.round(totalKm/10)*10);
    const lblBase=jo.label?String(jo.label):"";
    const distTag=(jo.showDistance!==false&&kmRounded>=40)?`约 ${kmRounded} km`:"";
    const fullLbl=[lblBase,distTag].filter(Boolean).join(" · ");
    if(fullLbl&&prog>=0.45){
     const mid=active[Math.floor(active.length*0.52)];
     _drawMapLabel(mid[0],mid[1],fullLbl,jo.labelSide||"right",18,rc);
    }
    return {tip,points:dense,km:kmRounded};
   },
   spread(ref,so={}){
    // Animated geographic diffusion wave (Little Ice Age cooling, Black Death/Smallpox, Chili/Sugar/Coffee spread!)
    const info=_resolveGeoPlaceStrict(ref,"M.spread");
    if(!info)return null;
    const prog=clamp(so.progress??1,0,1);
    if(prog<=0.01)return null;
    const pt=proj(info.lon,info.lat);
    if(pt[0]<x0-120||pt[0]>x1+120||pt[1]<y0-120||pt[1]>y1+120)return null;
    frameMapElements++;
    const km=Math.max(60,Number(so.radiusKm??550));
    const latDeg=km/111.3;
    const rx=Math.max(22,latDeg*scale*prog);
    const ry=Math.max(18,latDeg*scale*prog);
    const sc=col(so.color||"coral");
    c.save();inkOff++;
    try{
     clipFrame();
     if(so.clipLand!==false){traceLandPath();c.clip();}
     const rg=c.createRadialGradient(pt[0],pt[1],rx*0.08,pt[0],pt[1],rx);
     rg.addColorStop(0,tint(sc,0.34*prog));
     rg.addColorStop(0.65,tint(sc,0.16*prog));
     rg.addColorStop(1,tint(sc,0));
     c.fillStyle=rg;c.beginPath();c.ellipse(pt[0],pt[1],rx,ry,0,0,Math.PI*2);c.fill();
     // Concentric pulsing shockwave rings
     for(let k=0;k<3;k++){
      const wf=((currentT*0.42+k/3)%1)*prog;
      if(wf<=0.05)continue;
      c.strokeStyle=tint(sc,0.58*(1-wf));c.lineWidth=1.8;
      c.beginPath();c.ellipse(pt[0],pt[1],rx*wf,ry*wf,0,0,Math.PI*2);c.stroke();
     }
     c.strokeStyle=tint(sc,0.55*prog);c.lineWidth=1.6;c.setLineDash([6,5]);
     c.beginPath();c.ellipse(pt[0],pt[1],rx,ry,0,0,Math.PI*2);c.stroke();c.setLineDash([]);
    }finally{inkOff--;}
    c.restore();
    if(so.label&&prog>=0.5){
     _drawMapLabel(pt[0],pt[1],String(so.label),so.labelSide||"above",18,sc);
    }
    return {x:pt[0],y:pt[1],r:rx};
   },
   applyState(stateMap,ao={}){
    // Cross-Shot Cumulative Territory State Inheritance (prevents forgetting already-annexed states in s4/s5!)
    if(!stateMap||typeof stateMap!=="object")return;
    for(const [tid,owner] of Object.entries(stateMap)){
     const tKey=String(tid||"").trim().toLowerCase();
     const ownKey=String(owner||tKey).trim().toLowerCase();
     if(!tKey)continue;
     if(ownKey!==tKey){
      api.territory(tKey,{ownerColor:ownKey,annexProgress:1,unified:true,showLabel:false,...(ao[tKey]||{})});
     }else{
      const isUnifier=Object.values(stateMap).filter(v=>String(v).toLowerCase()===tKey).length>1;
      api.territory(tKey,{unified:isUnifier,...(ao[tKey]||{})});
     }
    }
   },
   city(ref,co={}){
    const info=_resolveGeoPlaceStrict(ref,"M.city");
    if(!info)return null;
    const pt=proj(info.lon,info.lat);
    if(pt[0]<innerBox[0]-6||pt[0]>innerBox[2]+6||pt[1]<innerBox[1]-6||pt[1]>innerBox[3]+6)return null;
    frameMapElements++;
    const kind=String(co.kind||info.kind||"city").toLowerCase();
    const cc=col(co.color||(kind==="capital"?"sun":kind==="battle"?"coral":kind==="pass"?"teal":"ink"));
    const r=co.r??(kind==="capital"?7:kind==="battle"?8:5);
    c.save();inkOff++;
    try{
     clipFrame();
     if(kind==="battle"){
      const pRing=clamp(co.pulse??0.75,0.1,1);
      const wave1=(currentT*0.9)%1;
      c.beginPath();c.arc(pt[0],pt[1],r+6+14*wave1,0,Math.PI*2);
      c.strokeStyle=tint(cc,0.65*(1-wave1));c.lineWidth=2.2;c.stroke();
      c.beginPath();c.arc(pt[0],pt[1],r+7*pRing,0,Math.PI*2);
      c.fillStyle=tint(cc,0.22);c.fill();
      // 8-point battle starburst flash
      c.fillStyle="#fde293";c.strokeStyle=cc;c.lineWidth=1.6;
      c.beginPath();
      for(let k=0;k<16;k++){
       const a=k*Math.PI/8,rr2=k%2===0?r+3.5:r*0.48;
       const sx=pt[0]+Math.cos(a)*rr2,sy=pt[1]+Math.sin(a)*rr2;
       if(k===0)c.moveTo(sx,sy);else c.lineTo(sx,sy);
      }
      c.closePath();c.fill();c.stroke();
     }else if(kind==="pass"){
      // Fortified mountain pass bastion diamond
      c.save();c.shadowColor="rgba(0,0,0,0.7)";c.shadowBlur=6;
      c.fillStyle=dark?"#0e1b2a":"#ffffff";c.strokeStyle=cc;c.lineWidth=2.4;
      c.beginPath();
      c.moveTo(pt[0],pt[1]-r-3);c.lineTo(pt[0]+r+3,pt[1]);c.lineTo(pt[0],pt[1]+r+3);c.lineTo(pt[0]-r-3,pt[1]);
      c.closePath();c.fill();c.stroke();
      c.fillStyle=cc;c.beginPath();c.arc(pt[0],pt[1],2.8,0,Math.PI*2);c.fill();
      c.restore();
     }else if(kind==="capital"){
      // Gold-rimmed imperial capital star medallion
      c.save();c.shadowColor="rgba(0,0,0,0.75)";c.shadowBlur=8;
      c.fillStyle=dark?"#141e2e":"#ffffff";c.strokeStyle=cc;c.lineWidth=2.2;
      c.beginPath();c.arc(pt[0],pt[1],r+2,0,Math.PI*2);c.fill();c.stroke();
      c.fillStyle=cc;c.beginPath();
      for(let k=0;k<10;k++){
       const a=-Math.PI/2+k*Math.PI/5,rr2=k%2===0?r*0.82:r*0.36;
       const sx=pt[0]+Math.cos(a)*rr2,sy=pt[1]+Math.sin(a)*rr2;
       if(k===0)c.moveTo(sx,sy);else c.lineTo(sx,sy);
      }
      c.closePath();c.fill();c.restore();
     }else{
      c.fillStyle=cc;c.beginPath();c.arc(pt[0],pt[1],r,0,Math.PI*2);c.fill();
      c.strokeStyle=dark?"#09121e":"#ffffff";c.lineWidth=1.5;c.stroke();
     }
    }finally{inkOff--;}
    c.restore();
    const nm=co.name!==undefined?co.name:info.name;
    if(nm&&co.showLabel!==false){
     const lsz=Math.max(18,co.size??18);
     _drawMapLabel(pt[0],pt[1],String(nm),co.side||"right",lsz,cc);
    }
    return {x:pt[0],y:pt[1],point:pt};
   },
   battle(ref,bo={}){
    const nm=bo.year?`${bo.name||(_resolveGeoPlace(ref)?.name||"")} · ${bo.year}`:(bo.name||(_resolveGeoPlace(ref)?.name||""));
    return api.city(ref,{...bo,kind:"battle",color:bo.color||"coral",name:nm,pulse:bo.progress??0.8});
   },
   yearBar(items,activeFrac=1,yo={}){
    if(!Array.isArray(items)||!items.length)return;
    const n=items.length,bhBar=34;
    const by=yo.y??(isFull?502:(y1-bhBar-10));
    const bx0=isFull?56:(x0+16),bx1=isFull?780:(x1-16),wBar=bx1-bx0;
    const frac=clamp(activeFrac,0,1);
    stageBoxes.push({kind:"year_bar",id:"year_bar_"+(++cardSeq),label:"yearBar",box:deviceBox(c,bx0,by,bx1,by+bhBar),alpha:c.globalAlpha});
    c.save();inkOff++;
    try{
     rr(c,bx0,by,wBar,bhBar,9);
     c.fillStyle=suppressText?standard.palette.paper:(dark?"rgba(9,15,26,0.88)":"rgba(255,252,245,0.92)");
     c.fill();
     if(!suppressText){c.strokeStyle=dark?"rgba(232,196,112,0.34)":"rgba(72,88,104,0.28)";c.lineWidth=1.1;c.stroke();}
     const lineY=by+bhBar*0.5;
     const sx0=bx0+22,sx1=bx1-22;
     c.strokeStyle=dark?"rgba(255,255,255,0.16)":"rgba(32,50,71,0.16)";c.lineWidth=2.5;
     c.beginPath();c.moveTo(sx0,lineY);c.lineTo(sx1,lineY);c.stroke();
     c.strokeStyle=col(yo.color||"sun");c.lineWidth=3.2;
     c.beginPath();c.moveTo(sx0,lineY);c.lineTo(lerp(sx0,sx1,frac),lineY);c.stroke();
     for(let i=0;i<n;i++){
      const f=n===1?0.5:i/(n-1),px=lerp(sx0,sx1,f),done=f<=frac+0.02;
      c.fillStyle=done?col(yo.color||"sun"):(dark?"#3b4d63":"#9fb0c2");
      c.beginPath();c.arc(px,lineY,done?5.2:3.6,0,Math.PI*2);c.fill();
     }
    }finally{inkOff--;}
    c.restore();
    const idx=Math.min(n-1,Math.max(0,Math.floor(frac*(n-0.001))));
    const activeItem=items[idx];
    const txt=typeof activeItem==="string"?activeItem:(activeItem&&activeItem.label?String(activeItem.label):"");
    if(txt&&yo.showActive!==false){
     const ax=lerp(bx0+78,bx1-78,n===1?0.5:idx/(n-1));
     label(c,txt,ax,by-6,{size:18,color:yo.color||"sun",side:"above",within:innerBox,pill:true,leader:false});
    }
   },
  };
  return api;
 }

 // A.excerpt(ctx, [x0,y0,x1,y1], {source, date, lines, text, highlights, annotation, color, progress, size})
 // Vox 风格古籍/文献高亮卡：自动折行大号排版 + 动态荧光笔逐条划重点 + 底部点评注释，零穿字零误报。
 function excerpt(c,boxIn,o={}){
  const box=normBox(boxIn||[880,152,1212,520]);
  if(!Array.isArray(box)||box.length!==4||!box.every(Number.isFinite))return null;
  const [x0,y0,x1,y1]=box,w=x1-x0,h=y1-y0;
  if(w<80||h<60)return null;
  const dark=standard.theme==="dark";
  const accent=col(o.color||"sun");
  const p=standard.palette;
  const prog=clamp(o.progress??1,0,1);
  let fsz=Math.max(19,o.size??21);
  let lineH=Math.round(fsz*1.64);
  const padX=22,maxTextW=Math.max(60,w-padX*2-8);

  const wrapWith=(str,sz)=>{
   const out=[];let cur="";
   c.save();c.font=`500 ${sz}px ${FONTS.sans}`;
   for(const ch of Array.from(String(str))){
    if(cur&&c.measureText(cur+ch).width>maxTextW){out.push(cur);cur=ch;}else cur+=ch;
   }
   c.restore();
   if(cur)out.push(cur);
   return out;
  };
  const rawLines=Array.isArray(o.lines)&&o.lines.length
   ? o.lines.map(s=>String(s||"").trim()).filter(Boolean)
   : String(o.text||"").split(/\n+/).map(s=>s.trim()).filter(Boolean);
  let wrapped=[];
  for(const rl of rawLines)for(const wl of wrapWith(rl,fsz))wrapped.push(wl);

  const hasHeader=Boolean(o.source||o.date);
  const annLines=[];
  if(o.annotation){
   c.save();c.font=`500 18px ${FONTS.sans}`;
   let cur="";
   for(const ch of Array.from(String(o.annotation))){
    if(cur&&c.measureText(cur+ch).width>maxTextW){annLines.push(cur);cur=ch;}else cur+=ch;
   }
   if(cur)annLines.push(cur);
   c.restore();
  }
  const visAnn=annLines.slice(0,2);
  const hasAnn=visAnn.length>0;
  let headerH=hasHeader?46:16;
  let annH=hasAnn?(visAnn.length===2?68:48):14;
  let availBodyH=Math.max(lineH,h-headerH-annH-16);
  let maxVisibleLines=Math.max(1,Math.floor(availBodyH/lineH));
  // Auto-compact typography cleanly when box height is tight so multi-line excerpts aren't silently chopped to 1 line!
  if(wrapped.length>maxVisibleLines){
   fsz=18;lineH=25;
   headerH=hasHeader?38:12;
   annH=hasAnn?(visAnn.length===2?54:36):10;
   wrapped=[];
   for(const rl of rawLines)for(const wl of wrapWith(rl,fsz))wrapped.push(wl);
   availBodyH=Math.max(lineH,h-headerH-annH-10);
   maxVisibleLines=Math.max(1,Math.floor(availBodyH/lineH));
  }
  const visLines=wrapped.slice(0,maxVisibleLines);
  if(wrapped.length>visLines.length){
   _pushSTIssue("excerpt_truncated",String(o.source||"excerpt").slice(0,28),`A.excerpt 卡片高度 h=${Math.round(h)} 不足，导致 ${wrapped.length-visLines.length} 行原典正文被截断！请增高卡片高度（建议 h>=220）或精简引文行数`);
  }
  const blockH=visLines.length*lineH;
  const bodyStartY=y0+headerH+Math.max(16,Math.round((availBodyH-blockH)*0.42)+fsz*0.58);
  const highlights=(Array.isArray(o.highlights)?o.highlights:[]).map(s=>String(s||"").trim()).filter(Boolean);

  // If A.excerpt floats over an underlying full-bleed map, retire covered background map labels
  // (they are physically occluded by the opaque frosted archival card).
  const excDev=deviceBox(c,x0,y0,x1,y1);
  for(let li=labels.length-1;li>=0;li--){
   const lb=labels[li];
   if((lb.role==="scene3d_pill"||lb.role==="map_watermark")&&Array.isArray(lb.bounds)&&lb.bounds.length===4){
    const iwO=Math.min(lb.bounds[2],excDev[2])-Math.max(lb.bounds[0],excDev[0]);
    const ihO=Math.min(lb.bounds[3],excDev[3])-Math.max(lb.bounds[1],excDev[1]);
    if(iwO>2&&ihO>2)labels.splice(li,1);
   }
  }
  c.save();
  inkOff++;
  try{
   // Archival paper / obsidian editorial panel
   rr(c,x0,y0,w,h,14);
   c.fillStyle=dark?"rgba(12,19,31,0.94)":"#faf4e8";c.fill();
   c.strokeStyle=tint(accent,dark?0.45:0.42);c.lineWidth=1.4;c.stroke();
   // Left editorial accent stripe
   c.save();rr(c,x0,y0,w,h,14);c.clip();
   c.fillStyle=accent;c.fillRect(x0,y0,5,h);
   if(hasHeader){
    c.fillStyle=tint(accent,dark?0.10:0.08);c.fillRect(x0+5,y0,w-5,42);
    c.strokeStyle=dark?"rgba(255,255,255,0.08)":"rgba(32,50,71,0.10)";c.lineWidth=1;
    c.beginPath();c.moveTo(x0+5,y0+42);c.lineTo(x1,y0+42);c.stroke();
   }
   if(hasAnn){
    c.strokeStyle=dark?"rgba(255,255,255,0.10)":"rgba(32,50,71,0.12)";c.lineWidth=1;
    c.beginPath();c.moveTo(x0+18,y1-annH+2);c.lineTo(x1-18,y1-annH+2);c.stroke();
   }
   // Animated Vox marker-pen highlights behind matching phrases (skipped in suppressText probe!)
   if(!suppressText&&highlights.length&&prog>0.02){
    c.font=`500 ${fsz}px ${FONTS.sans}`;
    const totalHL=highlights.length;
    for(let hi=0;hi<totalHL;hi++){
     const phrase=highlights[hi];
     const hProg=clamp((prog*totalHL)-hi,0,1);
     if(hProg<=0.01)continue;
     for(let li=0;li<visLines.length;li++){
      const ln=visLines[li];
      const pos=ln.indexOf(phrase);
      if(pos<0)continue;
      const preW=c.measureText(ln.slice(0,pos)).width;
      const phW=c.measureText(phrase).width;
      const hx=x0+padX+preW-3,hy=bodyStartY+li*lineH-fsz*0.58;
      rr(c,hx,hy,(phW+6)*hProg,fsz*1.20,4);
      c.fillStyle=tint(accent,dark?0.42:0.36);c.fill();
     }
    }
   }
   c.restore();
  }finally{inkOff--;}

  noAvoid=true;
  try{
   if(hasHeader){
    const hdr=[o.source,o.date].filter(Boolean).join(" · ");
    text(c,hdr,x0+18,y0+21,18,dark?tint(accent,0.95):accent,"left","sans",600);
    if(labels.length)labels[labels.length-1].role="card";
   }
   for(let li=0;li<visLines.length;li++){
    text(c,visLines[li],x0+padX,bodyStartY+li*lineH,fsz,p.ink,"left","sans",500);
    if(labels.length)labels[labels.length-1].role="card";
   }
   if(hasAnn){
    const annTop=y1-annH+(visAnn.length===2?22:25);
    for(let ai=0;ai<visAnn.length;ai++){
     text(c,visAnn[ai],x0+padX,annTop+ai*24,18,dark?tint(accent,0.92):p.muted,"left","sans",500);
     if(labels.length)labels[labels.length-1].role="card";
    }
   }
  }finally{noAvoid=false;}

  const exId=++cardSeq;
  const exBoxDev=deviceBox(c,x0,y0,x1,y1);
  cardBoxes.push({
   id:exId,
   title:String(o.source||"excerpt").slice(0,30),
   box:exBoxDev,
   alpha:c.globalAlpha,
  });
  stageBoxes.push({
   kind:"excerpt",
   id:"excerpt_"+exId,
   label:String(o.source||"excerpt").slice(0,28),
   box:exBoxDev,
   alpha:c.globalAlpha,
  });
  c.restore();
  if(tracking)ink.push(box);
  if(measuringStageFit)stageMeasureBoxes.push(box);
  return boxOf(x0,y0,w,h);
 }

 // ---- Theme-Cohesive Editorial Dual-Comparison Panel: A.compare ------------------------------
 // A.compare(ctx, [x0,y0,x1,y1], { left:{title,sub,lines,color}, right:{title,sub,lines,color}, bridge, progress })
 // 专治在深色夜江/暗色舞台上手绘刺眼大白块对比卡片的视觉撕裂：磨砂深蓝/宣纸双栏对照，自带中心分割线与收束结论条，零碰撞登记。
 function compare(c,boxIn,o={}){
  const box=normBox(boxIn||[110,200,1170,516]);
  if(!Array.isArray(box)||box.length!==4||!box.every(Number.isFinite))return null;
  const [x0,y0,x1,y1]=box,w=x1-x0,h=y1-y0;
  if(w<220||h<140)return null;
  const prog=clamp(o.progress??1,0,1);
  if(prog<=0.02)return null;
  const dark=standard.theme==="dark";
  const p=standard.palette;
  const L=o.left||{},R=o.right||{};
  const lc=col(L.color||"coral"),rc=col(R.color||"blue"),bc=col(o.bridgeColor||"sun");
  const hasBridge=Boolean(o.bridge);
  const bridgeH=hasBridge?54:0;
  const bodyH=h-bridgeH;
  const midX=x0+w*0.5;
  const cmpDev=deviceBox(c,x0,y0,x1,y1);
  for(let li=labels.length-1;li>=0;li--){
   const lb=labels[li];
   if((lb.role==="scene3d_pill"||lb.role==="map_watermark")&&Array.isArray(lb.bounds)&&lb.bounds.length===4){
    const iwO=Math.min(lb.bounds[2],cmpDev[2])-Math.max(lb.bounds[0],cmpDev[0]);
    const ihO=Math.min(lb.bounds[3],cmpDev[3])-Math.max(lb.bounds[1],cmpDev[1]);
    if(iwO>2&&ihO>2)labels.splice(li,1);
   }
  }
  const wrapCol=(arr,maxW,fsz)=>{
   const out=[];
   c.save();c.font=`500 ${fsz}px ${FONTS.sans}`;
   for(const raw of (Array.isArray(arr)?arr:[])){
    let cur="";
    for(const ch of Array.from(String(raw||"").trim())){
     if(cur&&c.measureText(cur+ch).width>maxW){out.push(cur);cur=ch;}else cur+=ch;
    }
    if(cur)out.push(cur);
   }
   c.restore();
   return out;
  };
  c.save();
  inkOff++;
  try{
   rr(c,x0,y0,w,h,16);
   c.fillStyle=dark?"rgba(10,18,30,0.92)":"rgba(250,244,232,0.96)";c.fill();
   c.strokeStyle=dark?"rgba(232,196,120,0.34)":"rgba(92,76,56,0.30)";c.lineWidth=1.4;c.stroke();
   c.save();rr(c,x0,y0,w,h,16);c.clip();
   // Subtle colored header wash per column
   c.fillStyle=tint(lc,dark?0.12:0.09);c.fillRect(x0,y0,w*0.5,58);
   c.fillStyle=tint(rc,dark?0.12:0.09);c.fillRect(midX,y0,w*0.5,58);
   c.fillStyle=lc;c.fillRect(x0,y0,w*0.5,4);
   c.fillStyle=rc;c.fillRect(midX,y0,w*0.5,4);
   // Luminous center divider
   const dg=c.createLinearGradient(midX,y0+16,midX,y0+bodyH-14);
   dg.addColorStop(0,"rgba(255,255,255,0)");
   dg.addColorStop(0.5,dark?"rgba(240,210,144,0.42)":"rgba(92,76,56,0.32)");
   dg.addColorStop(1,"rgba(255,255,255,0)");
   c.strokeStyle=dg;c.lineWidth=1.6;
   c.beginPath();c.moveTo(midX,y0+16);c.lineTo(midX,y0+bodyH-14);c.stroke();
   if(hasBridge){
    c.fillStyle=tint(bc,dark?0.11:0.10);c.fillRect(x0,y1-bridgeH,w,bridgeH);
    c.strokeStyle=tint(bc,0.35);c.lineWidth=1.1;
    c.beginPath();c.moveTo(x0+22,y1-bridgeH);c.lineTo(x1-22,y1-bridgeH);c.stroke();
   }
   c.restore();
  }finally{inkOff--;}
  const colPad=28,colW=w*0.5-colPad*2;
  const drawSide=(side,sx0,ac,pSide)=>{
   if(pSide<=0.02)return;
   const cx=sx0+w*0.25;
   noAvoid=true;
   try{
    if(side.title){
     text(c,String(side.title),cx,y0+30,22,ac,"center","sans",700);
     if(labels.length)labels[labels.length-1].role="card";
    }
    let cy=y0+84;
    if(side.sub){
     text(c,String(side.sub),cx,cy,19,p.ink,"center","sans",600);
     if(labels.length)labels[labels.length-1].role="card";
     cy+=36;
    }
    const fsz=19,lh=30;
    const vis=wrapCol(side.lines||[],colW,fsz).slice(0,Math.max(1,Math.floor((y0+bodyH-cy-14)/lh)));
    for(let i=0;i<vis.length;i++){
     text(c,vis[i],cx,cy+i*lh,fsz,p.ink,"center","sans",500);
     if(labels.length)labels[labels.length-1].role="card";
    }
   }finally{noAvoid=false;}
  };
  drawSide(L,x0,lc,clamp(prog*2.2,0,1));
  drawSide(R,midX,rc,clamp((prog-0.25)*2.2,0,1));
  if(hasBridge&&prog>=0.55){
   noAvoid=true;
   try{
    text(c,String(o.bridge),midX,y1-bridgeH*0.5,20,bc,"center","sans",700);
    if(labels.length)labels[labels.length-1].role="card";
   }finally{noAvoid=false;}
  }
  const cId=++cardSeq;
  cardBoxes.push({id:cId,title:String(L.title||"compare").slice(0,30),box:cmpDev,alpha:c.globalAlpha});
  stageBoxes.push({kind:"compare",id:"compare_"+cId,label:String(L.title||"compare").slice(0,28),box:cmpDev,alpha:c.globalAlpha});
  c.restore();
  if(tracking)ink.push(box);
  if(measuringStageFit)stageMeasureBoxes.push(box);
  return boxOf(x0,y0,w,h);
 }

 // ---- Era-Aware & Slot-Based Cross-Disciplinary Cutaway Theater: A.drama ---------------------
 // A.drama(ctx, "full", { era:"ancient_cn"|"modern_intl"|"classical_west"|"stem",
 //   backdrop:"palace_cn"|"moon_river"|"battlefield"|"conference_hall"|"war_room"|"agora"|"lab"|"studio_dark",
 //   layout:"duel"|"trio"|"left_panel"|"center_focus", banner, boat })
 // 严守文明时代一致（现代政要绝不戴中国古帝冕旒！）、槽位互斥防重叠、180°跨镜站位一致与全包围盒碰撞登记。
 function drama(c,boxIn,o={}){
  const isFull=o.fullBleed===true||boxIn==="full"||(Array.isArray(boxIn)&&boxIn[0]<=16&&boxIn[2]>=1264);
  const box=isFull?[0,128,1280,554]:normBox(boxIn||[64,142,1216,538]);
  if(!Array.isArray(box)||box.length!==4||!box.every(Number.isFinite))return null;
  const [x0,y0,x1,y1]=box,bw=x1-x0,bh=y1-y0;
  const dark=standard.theme==="dark";
  const rad=isFull?0:(o.radius??14);
  const innerBox=isFull?[52,144,1228,536]:[x0+10,y0+10,x1-10,y1-10];
  const cont=(payload&&payload.shot&&payload.shot.continuity)||{};
  const expectedEra=String(cont.visual_era||o.era||"").trim().toLowerCase();
  const rawBd=String(o.backdrop||"").trim().toLowerCase()||(expectedEra==="modern_intl"?"conference_hall":expectedEra==="classical_west"?"agora":expectedEra==="stem"?"lab":"palace_cn");
  let bd=rawBd==="palace"?"palace_cn":rawBd;

  // Era-Backdrop Hard Anachronism Firewall
  if(expectedEra==="modern_intl"&&(bd==="palace_cn"||bd==="moon_river"||bd==="study_cn")){
   _pushSTIssue("era_anachronism",`backdrop:${rawBd}`,`近现代/国际史题材(era=modern_intl)严禁使用中式古景 backdrop="${rawBd}"！请改用 "conference_hall" 或 "war_room"`);
   bd="war_room";
  }else if(expectedEra==="classical_west"&&(bd==="palace_cn"||bd==="moon_river"||bd==="study_cn")){
   _pushSTIssue("era_anachronism",`backdrop:${rawBd}`,`古典西方题材(era=classical_west)严禁使用中式古景 backdrop="${rawBd}"！请改用 "agora"`);
   bd="agora";
  }else if(expectedEra==="ancient_cn"&&(bd==="conference_hall"||bd==="war_room")){
   _pushSTIssue("era_anachronism",`backdrop:${rawBd}`,`中国古代题材(era=ancient_cn)严禁使用现代会议室 backdrop="${rawBd}"！请改用 "palace_cn" / "study_cn" / "moon_river" / "battlefield"`);
   bd="palace_cn";
  }

  const layoutMode=String(o.layout||"duel").trim().toLowerCase();
  const SLOTS={
   duel:{left:[330,398],right:[950,398],center:[640,398]},
   trio:{left:[245,404],center:[640,404],right:[1035,404]},
   left_panel:{left:[205,404],right:[495,404],center:[350,404]},
   center_focus:{center:[640,398],left:[320,398],right:[960,398]},
  };
  const activeSlots=SLOTS[layoutMode]||SLOTS.duel;
  const panelBox=layoutMode==="left_panel"?[676,152,1230,514]:[820,152,1230,514];
  const clipFrame=()=>{if(isFull){c.beginPath();c.rect(x0,y0,bw,bh);c.clip();}else{rr(c,x0,y0,bw,bh,rad);c.clip();}};

  c.save();inkOff++;
  try{
   c.save();clipFrame();
   if(bd==="moon_river"){
    // Poetic Chinese Ink-Wash Moonlit River Tableau (《前赤壁赋》/唐诗宋词)
    const sky=c.createLinearGradient(x0,y0,x0,y1);
    if(dark){sky.addColorStop(0,"#091422");sky.addColorStop(0.55,"#13263a");sky.addColorStop(0.72,"#183044");sky.addColorStop(1,"#091420");}
    else{sky.addColorStop(0,"#dfe6ea");sky.addColorStop(0.6,"#ede8dc");sky.addColorStop(1,"#cad7df");}
    c.fillStyle=sky;c.fillRect(x0,y0,bw,bh);
    const mx=x0+bw*(o.moonX??(layoutMode==="left_panel"?0.12:0.26)),my=y0+bh*0.22;
    if(o.moon!==false){
     const mg=c.createRadialGradient(mx,my,10,mx,my,115);
     mg.addColorStop(0,dark?"rgba(255,245,214,0.92)":"rgba(255,248,224,0.95)");
     mg.addColorStop(0.28,dark?"rgba(246,218,152,0.34)":"rgba(232,204,136,0.32)");
     mg.addColorStop(1,"rgba(246,218,152,0)");
     c.fillStyle=mg;c.beginPath();c.arc(mx,my,115,0,Math.PI*2);c.fill();
     c.fillStyle=dark?"#fff6dc":"#fff9e6";c.beginPath();c.arc(mx,my,26,0,Math.PI*2);c.fill();
    }
    const waterY=y0+bh*0.66;
    const drawHill=(amp,freq,phase,baseY,fillCol)=>{
     c.beginPath();c.moveTo(x0,waterY);
     for(let px=x0;px<=x1;px+=16){
      const f=(px-x0)/bw;
      const h=Math.sin(f*freq+phase)*amp+Math.sin(f*freq*2.3+phase*1.7)*amp*0.35;
      c.lineTo(px,baseY-Math.abs(h));
     }
     c.lineTo(x1,waterY);c.closePath();c.fillStyle=fillCol;c.fill();
    };
    drawHill(85,4.2,0.8,waterY-18,dark?"rgba(28,48,68,0.52)":"rgba(128,144,158,0.28)");
    drawHill(62,5.6,2.1,waterY-6,dark?"rgba(18,34,50,0.72)":"rgba(96,114,130,0.38)");
    drawHill(42,7.1,3.5,waterY+4,dark?"rgba(12,24,36,0.88)":"rgba(68,84,98,0.48)");
    const wg=c.createLinearGradient(x0,waterY,x0,y1);
    wg.addColorStop(0,dark?"#102234":"#b8cad6");wg.addColorStop(1,dark?"#07111c":"#98b2c4");
    c.fillStyle=wg;c.fillRect(x0,waterY,bw,y1-waterY);
    for(let ri=0;ri<14;ri++){
     const ry=waterY+12+ri*9.5;
     const drift=Math.sin(currentT*1.3+ri*1.1)*12;
     const rw=Math.max(18,(120-ri*6)+Math.sin(currentT*1.8+ri)*14);
     c.strokeStyle=dark?`rgba(252,226,158,${Math.max(0.08,0.42-ri*0.024)})`:`rgba(255,248,220,${Math.max(0.12,0.52-ri*0.025)})`;
     c.lineWidth=2.0;c.beginPath();c.moveTo(mx-rw*0.5+drift,ry);c.lineTo(mx+rw*0.5+drift,ry);c.stroke();
    }
    // Graceful low skiff deck placed cleanly beneath actor waist/seats so actors sit ON the boat, never crashing!
    if(o.boat!==false){
     const bx=layoutMode==="left_panel"?(x0+bw*0.275):(x0+bw*0.50);
     const halfHull=layoutMode==="left_panel"?230:360;
     const by=y0+bh*0.81+Math.sin(currentT*1.1)*2.0;
     c.fillStyle=dark?"rgba(12,22,36,0.86)":"#2d3c4a";
     c.strokeStyle="rgba(244,210,136,0.44)";c.lineWidth=1.6;
     c.beginPath();
     c.moveTo(bx-halfHull,by-8);
     c.quadraticCurveTo(bx,by+14,bx+halfHull,by-8);
     c.lineTo(bx+halfHull*0.86,by+14);
     c.quadraticCurveTo(bx,by+26,bx-halfHull*0.86,by+14);
     c.closePath();c.fill();c.stroke();
    }
   }else if(bd==="study_cn"){
    // Intimate Ancient Chinese Scholar Study / Teahouse Salon (聊斋夜话 / 明清日记 / 红楼美学 / 文人雅集)
    const sg=c.createRadialGradient(x0+bw*0.42,y0+bh*0.36,36,x0+bw*0.5,y0+bh*0.5,bw*0.68);
    sg.addColorStop(0,dark?"#201b16":"#f5eee1");sg.addColorStop(0.55,dark?"#13151d":"#e9dfcc");sg.addColorStop(1,dark?"#080c14":"#d9ccb4");
    c.fillStyle=sg;c.fillRect(x0,y0,bw,bh);
    const deskY=y1-90;
    // Wooden lattice moon-window (花窗窗棂) centered subtly on left/center back wall
    const wx=layoutMode==="left_panel"?(x0+bw*0.27):(x0+bw*0.50),wy=y0+bh*0.36,wr=96;
    c.save();
    c.beginPath();c.arc(wx,wy,wr,0,Math.PI*2);c.clip();
    const wg3=c.createRadialGradient(wx,wy-16,12,wx,wy,wr);
    wg3.addColorStop(0,dark?"rgba(244,218,162,0.18)":"rgba(255,248,228,0.65)");
    wg3.addColorStop(1,dark?"rgba(24,42,64,0.22)":"rgba(182,196,208,0.25)");
    c.fillStyle=wg3;c.fillRect(wx-wr,wy-wr,wr*2,wr*2);
    c.strokeStyle=dark?"rgba(176,136,88,0.24)":"rgba(104,76,44,0.26)";c.lineWidth=1.4;
    for(let g=-wr;g<=wr;g+=32){
     c.beginPath();c.moveTo(wx+g,wy-wr);c.lineTo(wx+g,wy+wr);
     c.moveTo(wx-wr,wy+g);c.lineTo(wx+wr,wy+g);c.stroke();
    }
    c.restore();
    c.strokeStyle=dark?"rgba(196,154,96,0.34)":"rgba(104,76,44,0.38)";c.lineWidth=2.2;
    c.beginPath();c.arc(wx,wy,wr,0,Math.PI*2);c.stroke();
    // Subtle warm candlelight glow near desk edge
    const lx=layoutMode==="left_panel"?(x0+bw*0.27):(x0+bw*0.50);
    const cg2=c.createRadialGradient(lx,deskY-12,4,lx,deskY-12,115);
    cg2.addColorStop(0,"rgba(252,196,98,0.22)");cg2.addColorStop(1,"rgba(252,196,98,0)");
    c.fillStyle=cg2;c.beginPath();c.arc(lx,deskY-12,115,0,Math.PI*2);c.fill();
    // Timber study table horizon cleanly below actor busts
    const tg2=c.createLinearGradient(x0,deskY,x0,y1);
    tg2.addColorStop(0,dark?"#211914":"#b89d7c");tg2.addColorStop(1,dark?"#0c0e14":"#967a5a");
    c.fillStyle=tg2;c.fillRect(x0,deskY,bw,y1-deskY);
    c.strokeStyle=dark?"rgba(224,180,108,0.28)":"rgba(84,60,36,0.30)";c.lineWidth=1.4;
    c.beginPath();c.moveTo(x0,deskY);c.lineTo(x1,deskY);c.stroke();
   }else if(bd==="palace_cn"){
    // Grand Chinese Imperial Court Hall (秦汉唐宋朝堂权谋)
    const pg=c.createRadialGradient(x0+bw*0.5,y0+bh*0.35,40,x0+bw*0.5,y0+bh*0.5,bw*0.65);
    pg.addColorStop(0,dark?"#26191c":"#f4ecde");pg.addColorStop(0.55,dark?"#141824":"#e8dcc8");pg.addColorStop(1,dark?"#080d16":"#d8cab2");
    c.fillStyle=pg;c.fillRect(x0,y0,bw,bh);
    const floorY=y1-88;
    const fg=c.createLinearGradient(x0,floorY,x0,y1);
    fg.addColorStop(0,dark?"rgba(180,128,72,0.14)":"rgba(120,90,56,0.14)");fg.addColorStop(1,"rgba(0,0,0,0.45)");
    c.fillStyle=fg;c.fillRect(x0,floorY,bw,y1-floorY);
    c.strokeStyle=dark?"rgba(232,188,108,0.22)":"rgba(118,86,48,0.25)";c.lineWidth=1.2;
    c.beginPath();c.moveTo(x0,floorY);c.lineTo(x1,floorY);c.stroke();
    for(const px of [x0+90,x0+bw*0.27,x0+bw*0.73,x1-90]){
     c.fillStyle=dark?"rgba(88,30,28,0.42)":"rgba(148,68,54,0.22)";
     c.fillRect(px-14,y0,28,floorY-y0);
     c.strokeStyle="rgba(236,192,108,0.20)";c.lineWidth=1;c.strokeRect(px-14,y0,28,floorY-y0);
     const lg=c.createRadialGradient(px,y0+58,4,px,y0+58,68);
     lg.addColorStop(0,"rgba(252,196,94,0.30)");lg.addColorStop(1,"rgba(252,196,94,0)");
     c.fillStyle=lg;c.beginPath();c.arc(px,y0+58,68,0,Math.PI*2);c.fill();
    }
   }else if(bd==="conference_hall"){
    // Modern International Summit / Bretton Woods / Diplomatic Assembly Hall
    const cg=c.createRadialGradient(x0+bw*0.5,y0+bh*0.32,40,x0+bw*0.5,y0+bh*0.5,bw*0.68);
    cg.addColorStop(0,dark?"#18263a":"#eceef2");cg.addColorStop(0.55,dark?"#0e1726":"#dfe4ec");cg.addColorStop(1,dark?"#070d17":"#cfd7e3");
    c.fillStyle=cg;c.fillRect(x0,y0,bw,bh);
    // Subtle vertical architectural acoustic wood/slate slats
    c.strokeStyle=dark?"rgba(156,192,232,0.06)":"rgba(38,56,82,0.08)";c.lineWidth=1;
    for(let sx=x0+40;sx<x1;sx+=36){c.beginPath();c.moveTo(sx,y0);c.lineTo(sx,y1-92);c.stroke();}
    // Subtle translucent meridian-globe emblem watermark on center backdrop wall
    const gx=x0+bw*0.5,gy=y0+bh*0.38,gr=92;
    c.strokeStyle=dark?"rgba(156,204,244,0.10)":"rgba(42,74,112,0.12)";c.lineWidth=1.2;
    c.beginPath();c.arc(gx,gy,gr,0,Math.PI*2);c.stroke();
    c.beginPath();c.ellipse(gx,gy,gr*0.48,gr,0,0,Math.PI*2);c.stroke();
    c.beginPath();c.moveTo(gx-gr,gy);c.lineTo(gx+gr,gy);c.moveTo(gx,gy-gr);c.lineTo(gx,gy+gr);c.stroke();
    // Sleek conference desk horizon below portraits
    const deskY=y1-92;
    const dg=c.createLinearGradient(x0,deskY,x0,y1);
    dg.addColorStop(0,dark?"#1b2534":"#c6b8a2");dg.addColorStop(1,dark?"#09101a":"#a89880");
    c.fillStyle=dg;c.fillRect(x0,deskY,bw,y1-deskY);
    c.strokeStyle=dark?"rgba(228,196,132,0.28)":"rgba(72,58,42,0.28)";c.lineWidth=1.5;
    c.beginPath();c.moveTo(x0,deskY);c.lineTo(x1,deskY);c.stroke();
   }else if(bd==="war_room"){
    // Modern Cabinet / White House Midnight Crisis Study (1971 Nixon Shock, Central Bank Crisis)
    const wg2=c.createRadialGradient(x0+bw*0.5,y0+bh*0.38,40,x0+bw*0.5,y0+bh*0.5,bw*0.65);
    wg2.addColorStop(0,dark?"#1a202d":"#eae6de");wg2.addColorStop(1,dark?"#080c14":"#d2ccc0");
    c.fillStyle=wg2;c.fillRect(x0,y0,bw,bh);
    // Tall architectural blind window shafts casting cool silver moonlight
    for(const wx of [x0+bw*0.18,x0+bw*0.50,x0+bw*0.82]){
     c.fillStyle=dark?"rgba(116,164,218,0.05)":"rgba(52,72,98,0.06)";
     c.fillRect(wx-68,y0+16,136,bh-120);
     c.strokeStyle=dark?"rgba(148,188,232,0.09)":"rgba(52,72,98,0.10)";c.lineWidth=1;
     for(let sy=y0+28;sy<y1-104;sy+=18){c.beginPath();c.moveTo(wx-68,sy);c.lineTo(wx+68,sy);c.stroke();}
    }
    const deskY=y1-92;
    c.fillStyle=dark?"rgba(22,28,40,0.92)":"rgba(164,148,128,0.45)";c.fillRect(x0,deskY,bw,y1-deskY);
    c.strokeStyle=dark?"rgba(242,192,102,0.26)":"rgba(86,68,46,0.28)";c.lineWidth=1.4;
    c.beginPath();c.moveTo(x0,deskY);c.lineTo(x1,deskY);c.stroke();
   }else if(bd==="battlefield"){
    const bg2=c.createLinearGradient(x0,y0,x0,y1);
    bg2.addColorStop(0,"#141422");bg2.addColorStop(0.58,"#2b181b");bg2.addColorStop(1,"#0c0d14");
    c.fillStyle=bg2;c.fillRect(x0,y0,bw,bh);
    const horY=y1-92;
    c.beginPath();c.moveTo(x0,y1);c.lineTo(x0,horY-18);
    for(let i=0;i<=16;i++){const px=x0+i*(bw/16);const py=horY-Math.abs(Math.sin(i*1.35)*36+Math.cos(i*2.4)*14);c.lineTo(px,py);}
    c.lineTo(x1,y1);c.closePath();c.fillStyle="#0d111a";c.fill();
    for(let ei=0;ei<24;ei++){
     const seed=(ei*73.13)%1;
     const ex=x0+((seed*1.7+currentT*0.04*(0.5+seed))%1)*bw;
     const ey=y1-(((ei*0.19+currentT*0.14*(0.6+seed))%1)*bh);
     c.fillStyle=`rgba(252,172,78,${0.25+0.45*Math.sin(currentT*3+ei)*0.5+0.25})`;
     c.beginPath();c.arc(ex,ey,1.6+(ei%3)*0.8,0,Math.PI*2);c.fill();
    }
   }else if(bd==="agora"){
    const ag=c.createLinearGradient(x0,y0,x1,y1);
    ag.addColorStop(0,dark?"#181c28":"#f2ece0");ag.addColorStop(1,dark?"#0d121c":"#ded4c0");
    c.fillStyle=ag;c.fillRect(x0,y0,bw,bh);
    const floorY=y1-84;
    c.fillStyle=dark?"rgba(224,200,156,0.06)":"rgba(104,88,64,0.08)";c.fillRect(x0,floorY,bw,y1-floorY);
    for(let ci=0;ci<6;ci++){
     const cx=x0+110+ci*((bw-220)/5);
     c.fillStyle=dark?"rgba(210,198,176,0.08)":"rgba(110,96,76,0.14)";
     c.fillRect(cx-12,y0+24,24,floorY-y0-24);c.fillRect(cx-18,y0+18,36,8);
    }
    const ray=c.createLinearGradient(x0+bw*0.2,y0,x0+bw*0.6,y1);
    ray.addColorStop(0,"rgba(252,220,148,0.14)");ray.addColorStop(1,"rgba(252,220,148,0)");
    c.fillStyle=ray;c.beginPath();c.moveTo(x0+bw*0.14,y0);c.lineTo(x0+bw*0.36,y0);c.lineTo(x0+bw*0.66,y1);c.lineTo(x0+bw*0.34,y1);c.closePath();c.fill();
   }else if(bd==="city_morning"){
    // Modern Crisp Dawn / Morning Commute Backdrop (清晨写字楼 / 早高峰地铁 — NO giant night moon!)
    const mg2=c.createLinearGradient(x0,y0,x0,y1);
    mg2.addColorStop(0,dark?"#1b2d46":"#cfe3f5");
    mg2.addColorStop(0.55,dark?"#2a4159":"#e9eff4");
    mg2.addColorStop(0.82,dark?"#4d4b48":"#f6dfc0");
    mg2.addColorStop(1,dark?"#151c28":"#d4c6b2");
    c.fillStyle=mg2;c.fillRect(x0,y0,bw,bh);
    const sx=x0+bw*0.78,sy=y1-96;
    const sg3=c.createRadialGradient(sx,sy,12,sx,sy,240);
    sg3.addColorStop(0,"rgba(255,214,132,0.34)");sg3.addColorStop(0.5,"rgba(246,178,104,0.12)");sg3.addColorStop(1,"rgba(246,178,104,0)");
    c.fillStyle=sg3;c.beginPath();c.arc(sx,sy,240,0,Math.PI*2);c.fill();
    const floorY=y1-88;
    const towers=[[90,90,150],[210,120,200],[370,84,125],[840,104,175],[990,130,210],[1145,86,145]];
    for(const [tx,tw2,th2] of towers){
     c.fillStyle=dark?"rgba(16,26,40,0.44)":"rgba(72,96,122,0.16)";
     c.fillRect(x0+tx,floorY-th2,tw2,th2);
     c.strokeStyle=dark?"rgba(248,214,148,0.12)":"rgba(255,255,255,0.32)";c.lineWidth=1;
     c.strokeRect(x0+tx,floorY-th2,tw2,th2);
    }
    c.fillStyle=dark?"rgba(14,21,32,0.88)":"rgba(156,168,180,0.42)";c.fillRect(x0,floorY,bw,y1-floorY);
    c.strokeStyle=dark?"rgba(246,204,132,0.28)":"rgba(96,112,128,0.28)";c.lineWidth=1.4;
    c.beginPath();c.moveTo(x0,floorY);c.lineTo(x1,floorY);c.stroke();
   }else if(bd==="city_night"){
    // Modern Midnight Office / Urban Night Backdrop (深夜格子间 / 算法压力)
    const ng=c.createLinearGradient(x0,y0,x0,y1);
    ng.addColorStop(0,dark?"#0a1220":"#d8e0ea");ng.addColorStop(0.75,dark?"#111d30":"#c6d0de");ng.addColorStop(1,dark?"#070c15":"#aebac9");
    c.fillStyle=ng;c.fillRect(x0,y0,bw,bh);
    const deskY=y1-90;
    const bldgs=[[70,130,185],[240,110,145],[930,135,195],[1090,115,155]];
    for(const [bx2,bw2,bh2] of bldgs){
     c.fillStyle=dark?"rgba(8,14,24,0.72)":"rgba(64,82,108,0.22)";
     c.fillRect(x0+bx2,deskY-bh2,bw2,bh2);
     for(let wy=deskY-bh2+14;wy<deskY-16;wy+=22){
      for(let wx2=x0+bx2+14;wx2<x0+bx2+bw2-18;wx2+=26){
       const lit=((wx2*13+wy*7)%11)<4;
       c.fillStyle=lit?(dark?"rgba(246,204,112,0.26)":"rgba(255,224,148,0.48)"):(dark?"rgba(120,164,212,0.06)":"rgba(48,68,96,0.08)");
       c.fillRect(wx2,wy,14,10);
      }
     }
    }
    c.fillStyle=dark?"rgba(14,20,30,0.94)":"rgba(142,154,168,0.44)";c.fillRect(x0,deskY,bw,y1-deskY);
    c.strokeStyle=dark?"rgba(128,178,224,0.24)":"rgba(68,84,104,0.26)";c.lineWidth=1.4;
    c.beginPath();c.moveTo(x0,deskY);c.lineTo(x1,deskY);c.stroke();
   }else{
    // Sleek STEM Thought-Experiment / Observational Theater ("lab" / "studio_dark")
    const lg2=c.createRadialGradient(x0+bw*0.5,y0+bh*0.38,40,x0+bw*0.5,y0+bh*0.5,bw*0.65);
    lg2.addColorStop(0,dark?"#122438":"#eef4f8");lg2.addColorStop(1,dark?"#08101c":"#d9e4ee");
    c.fillStyle=lg2;c.fillRect(x0,y0,bw,bh);
    const floorY=y1-86;
    c.strokeStyle=dark?"rgba(120,194,238,0.14)":"rgba(46,84,118,0.16)";c.lineWidth=1;
    c.beginPath();c.moveTo(x0,floorY);c.lineTo(x1,floorY);c.stroke();
   }
   if(isFull){
    const bg=standard.palette.paper||"#07101b";
    const tg=c.createLinearGradient(0,y0,0,y0+24);tg.addColorStop(0,bg);tg.addColorStop(1,"rgba(7,16,27,0)");
    c.fillStyle=tg;c.fillRect(x0,y0,bw,24);
    const bgd=c.createLinearGradient(0,y1-28,0,y1);bgd.addColorStop(0,"rgba(7,16,27,0)");bgd.addColorStop(1,bg);
    c.fillStyle=bgd;c.fillRect(x0,y1-28,bw,28);
   }
   c.restore();
   if(!isFull){
    rr(c,x0,y0,bw,bh,rad);
    c.strokeStyle=dark?"rgba(164,202,236,0.24)":"rgba(72,88,104,0.28)";c.lineWidth=1.4;c.stroke();
   }
  }finally{inkOff--;}
  c.restore();

  if(isFull)stageUsedCamera=true;
  if(tracking)ink.push(isFull?[70,148,1210,534]:box);
  if(measuringStageFit)stageMeasureBoxes.push(isFull?[70,148,1210,534]:box);

  let bannerBox=null;
  const rawBanner=o.banner==="auto"?(payload&&payload.shot&&payload.shot.time_window&&payload.shot.time_window.label||""):o.banner;
  if(rawBanner){
   const bStr=String(rawBanner);
   c.save();c.font=`600 18px ${FONTS.sans}`;const bwB=c.measureText(bStr).width+30;c.restore();
   const bx=isFull?54:(x0+14),by=isFull?150:(y0+12);
   bannerBox=[bx,by,bx+bwB,by+34];
   stageBoxes.push({kind:"banner",id:"banner_"+(++cardSeq),label:bStr.slice(0,26),box:deviceBox(c,bx,by,bx+bwB,by+34),alpha:c.globalAlpha});
   c.save();inkOff++;
   try{
    rr(c,bx,by,bwB,34,8);
    c.fillStyle=suppressText?standard.palette.paper:(dark?"rgba(9,15,26,0.86)":"rgba(255,252,245,0.92)");c.fill();
    if(!suppressText){c.strokeStyle=tint(col("sun"),0.5);c.lineWidth=1.1;c.stroke();}
   }finally{inkOff--;}
   noAvoid=true;
   try{
    text(c,bStr,bx+15,by+17,18,col("sun"),"left","sans",600);
    if(labels.length)labels[labels.length-1].role="map_watermark";
   }finally{noAvoid=false;}
   c.restore();
  }

  const actors=Object.create(null);

  // Era-aware Role Firewall & Canonicalization (supports per-actor ao.era & contemporary city_night/city_morning framing shots!)
  const shotStartYr=Number(cont&&cont.time_window&&cont.time_window.start_year);
  const isModernFramingShot=(bd==="city_night"||bd==="city_morning")||(Number.isFinite(shotStartYr)&&shotStartYr>=1950);
  const resolveRole=(rawRole,actorName,actorEra)=>{
   const r=String(rawRole||"").trim().toLowerCase();
   const effEra=String(actorEra||(isModernFramingShot?"modern_intl":expectedEra)||"").trim().toLowerCase();
   const CN_ROLES=new Set(["cn_emperor","emperor","king","cn_general","general","cn_minister","minister","spy","cn_scholar","scholar","poet","cn_lady","cn_woman","cn_peasant","cn_commoner","army"]);
   const MOD_ROLES=new Set(["statesman","president","leader","economist","diplomat","banker","citizen","modern_youth","worker","modern_thinker"]);
   if(effEra==="modern_intl"){
    if(CN_ROLES.has(r)){
     _pushSTIssue("era_anachronism",`${actorName||r}:${r}`,`近现代/国际史人物"${actorName||r}"严禁使用中国古代角色 role="${r}"！请改用 "statesman" / "economist" / "modern_thinker" / "modern_youth"`);
     return (r==="emperor"||r==="king"||r==="cn_emperor"||r==="general"||r==="cn_general")?"statesman":"economist";
    }
    if(r==="president"||r==="leader"||r==="statesman")return "statesman";
    if(r==="economist"||r==="diplomat"||r==="banker")return "economist";
    if(r==="modern_youth"||r==="worker"||r==="youth"||r==="employee")return "modern_youth";
    if(r==="modern_thinker"||r==="philosopher"||r==="thinker"||r==="writer")return "modern_thinker";
    if(r==="scientist"||r==="observer"||r==="citizen")return r;
    return "economist";
   }
   if(effEra==="classical_west"){
    if(r==="cn_emperor"||r==="emperor"||r==="cn_minister"||r==="minister"||r==="cn_scholar"||r==="cn_lady"||r==="cn_peasant"){
     _pushSTIssue("era_anachronism",`${actorName||r}:${r}`,`古典/近代西方人物"${actorName||r}"严禁使用中式官服 role="${r}"！请改用 "philosopher" / "west_monarch" / "west_general" / "west_colonist"`);
     return (r.includes("emperor"))?"west_monarch":(r.includes("minister")?"west_colonist":"philosopher");
    }
    if(r==="king"||r==="west_monarch")return "west_monarch";
    if(r==="general"||r==="west_general")return "west_general";
    if(r==="west_colonist"||r==="colonist"||r==="governor"||r==="planter"||r==="merchant")return "west_colonist";
    if(r==="philosopher"||r==="scholar")return "philosopher";
    return "philosopher";
   }
   if(effEra==="ancient_cn"){
    if(MOD_ROLES.has(r)){
     _pushSTIssue("era_anachronism",`${actorName||r}:${r}`,`中国古代人物"${actorName||r}"严禁使用现代西装 role="${r}"！请改用 "cn_emperor" / "cn_general" / "cn_minister" / "cn_scholar" / "cn_lady" / "cn_peasant"`);
     return "cn_minister";
    }
   }
   if(r==="emperor"||r==="king"||r==="cn_emperor")return "cn_emperor";
   if(r==="general"||r==="cn_general")return "cn_general";
   if(r==="minister"||r==="spy"||r==="cn_minister")return "cn_minister";
   if(r==="scholar"||r==="poet"||r==="cn_scholar")return "cn_scholar";
   if(r==="cn_lady"||r==="cn_woman"||r==="lady"||r==="woman")return "cn_lady";
   if(r==="cn_peasant"||r==="cn_commoner"||r==="peasant"||r==="commoner"||r==="courier"||r==="villager")return "cn_peasant";
   if(r==="president"||r==="leader"||r==="statesman")return "statesman";
   if(r==="economist"||r==="diplomat"||r==="banker")return "economist";
   if(r==="modern_youth"||r==="worker"||r==="youth"||r==="employee")return "modern_youth";
   if(r==="modern_thinker"||r==="thinker"||r==="writer")return "modern_thinker";
   if(r==="west_colonist"||r==="colonist"||r==="governor"||r==="planter"||r==="merchant")return "west_colonist";
   if(r==="west_monarch"||r==="west_general"||r==="philosopher"||r==="scientist"||r==="observer"||r==="citizen"||r==="army")return r;
   return effEra==="stem"?"observer":"cn_scholar";
  };

  const drawPortrait=(role,cx,cy,sc,accent,facing,status)=>{
   const dir=facing==="left"?-1:1;
   const fallen=status==="fallen"||status==="exiled";
   const bodyFill=fallen?(dark?"#1a202c":"#647080"):(dark?"#151f30":"#263445");
   const rimCol=fallen?"rgba(160,174,192,0.45)":accent;
   c.save();
   c.translate(cx,cy);
   c.scale(sc,sc);
   if(status==="triumphant"){
    const halo=c.createRadialGradient(0,-24,10,0,-24,78);
    halo.addColorStop(0,tint(accent,0.34));halo.addColorStop(1,"rgba(0,0,0,0)");
    c.fillStyle=halo;c.beginPath();c.arc(0,-24,78,0,Math.PI*2);c.fill();
   }
   c.fillStyle="rgba(0,0,0,0.40)";c.beginPath();c.ellipse(0,56,46,10,0,0,Math.PI*2);c.fill();

   if(role==="army"){
    for(let i=-1;i<=1;i++){
     const ox=i*26,oy=Math.abs(i)*5;
     c.fillStyle=bodyFill;c.strokeStyle=rimCol;c.lineWidth=1.8;
     c.beginPath();c.arc(ox,-28+oy,12,0,Math.PI*2);c.fill();c.stroke();
     c.beginPath();c.moveTo(ox-20,50+oy);c.quadraticCurveTo(ox-22,4+oy,ox-10,-12+oy);
     c.lineTo(ox+10,-12+oy);c.quadraticCurveTo(ox+22,4+oy,ox+20,50+oy);c.closePath();c.fill();c.stroke();
     c.strokeStyle=tint(rimCol,0.85);c.lineWidth=2.0;
     c.beginPath();c.moveTo(ox+dir*13,48+oy);c.lineTo(ox+dir*18,-60+oy);c.stroke();
     c.fillStyle="#fde293";c.beginPath();
     c.moveTo(ox+dir*18,-70+oy);c.lineTo(ox+dir*14,-56+oy);c.lineTo(ox+dir*22,-56+oy);c.closePath();c.fill();
    }
    c.fillStyle=tint(accent,0.75);c.beginPath();
    c.moveTo(-dir*16,-62);c.lineTo(-dir*16+dir*32,-52);c.lineTo(-dir*16,-40);c.closePath();c.fill();
    c.strokeStyle=rimCol;c.lineWidth=2.2;c.beginPath();c.moveTo(-dir*16,50);c.lineTo(-dir*16,-68);c.stroke();
   }else if(role==="modern_youth"){
    // ---- MODERN CASUAL YOUTH / OFFICE WORKER (Hoodie/open-collar silhouette, NO glasses — distinct from Sartre/Economist!) ----
    c.fillStyle=bodyFill;c.strokeStyle=rimCol;c.lineWidth=2.3;
    c.beginPath();
    c.moveTo(-36,52);c.quadraticCurveTo(-38,8,-14,-15);c.lineTo(14,-15);c.quadraticCurveTo(38,8,36,52);c.closePath();
    c.fill();c.stroke();
    // Open casual collar / hoodie strings
    c.strokeStyle=tint(rimCol,0.75);c.lineWidth=1.8;
    c.beginPath();c.moveTo(-12,-14);c.quadraticCurveTo(0,-2,12,-14);
    c.moveTo(-6,-7);c.lineTo(-7,14);c.moveTo(6,-7);c.lineTo(7,14);c.stroke();
    // Head + slightly tousled youthful hair (no spectacles)
    c.fillStyle=bodyFill;c.strokeStyle=rimCol;c.lineWidth=2.3;
    c.beginPath();c.arc(0,-38,17.2,0,Math.PI*2);c.fill();c.stroke();
    c.fillStyle=tint(rimCol,0.45);
    c.beginPath();c.arc(0,-42,17.5,Math.PI*1.02,Math.PI*1.98);
    c.lineTo(10,-48);c.lineTo(3,-54);c.lineTo(-6,-48);c.lineTo(-14,-50);c.closePath();c.fill();
   }else if(role==="modern_thinker"){
    // ---- MODERN PHILOSOPHER / INTELLECTUAL (Turtleneck + trench/blazer coat + notebook — distinct from suit-tie Statesman!) ----
    c.fillStyle=bodyFill;c.strokeStyle=rimCol;c.lineWidth=2.3;
    c.beginPath();
    c.moveTo(-40,52);c.lineTo(-42,6);c.quadraticCurveTo(-38,-14,-15,-16);c.lineTo(15,-16);c.quadraticCurveTo(38,-14,42,6);c.lineTo(40,52);c.closePath();
    c.fill();c.stroke();
    // Turtleneck collar band + open blazer sweep
    c.fillStyle=tint(rimCol,0.28);rr(c,-12,-22,24,14,4);c.fill();
    c.strokeStyle=tint(rimCol,0.85);c.lineWidth=1.8;
    c.beginPath();c.moveTo(-14,-14);c.lineTo(-24,10);c.lineTo(-14,50);
    c.moveTo(14,-14);c.lineTo(24,10);c.lineTo(14,50);c.stroke();
    // Head + swept-back thinker hair + thin rimmed spectacles
    c.fillStyle=bodyFill;c.strokeStyle=rimCol;c.lineWidth=2.3;
    c.beginPath();c.arc(0,-38,17.5,0,Math.PI*2);c.fill();c.stroke();
    c.fillStyle=tint(rimCol,0.34);
    c.beginPath();c.arc(0,-43,18.2,Math.PI*1.05,Math.PI*1.95);c.quadraticCurveTo(0,-55,-15,-45);c.closePath();c.fill();
    c.strokeStyle="#e6f0fa";c.lineWidth=1.5;
    c.beginPath();c.arc(-6,-37,4.2,0,Math.PI*2);c.arc(6,-37,4.2,0,Math.PI*2);c.moveTo(-1.8,-37);c.lineTo(1.8,-37);c.stroke();
   }else if(role==="statesman"||role==="economist"||role==="citizen"){
    // ---- MODERN 20TH/21ST-CENTURY EDITORIAL SUIT SILHOUETTE (Nixon / Keynes / White / Connally) ----
    // Structured tailored suit shoulders & jacket
    c.fillStyle=bodyFill;c.strokeStyle=rimCol;c.lineWidth=2.3;
    c.beginPath();
    c.moveTo(-40,52);
    c.lineTo(-42,8);
    c.quadraticCurveTo(-40,-12,-16,-16);
    c.lineTo(16,-16);
    c.quadraticCurveTo(40,-12,42,8);
    c.lineTo(40,52);
    c.closePath();c.fill();c.stroke();
    // Crisp white dress-shirt V-neck
    c.fillStyle=dark?"#dce6f2":"#f8fafc";
    c.beginPath();c.moveTo(-12,-15);c.lineTo(0,18);c.lineTo(12,-15);c.closePath();c.fill();
    // Tailored suit lapels
    c.strokeStyle=tint(rimCol,0.85);c.lineWidth=1.8;
    c.beginPath();c.moveTo(-14,-15);c.lineTo(-22,2);c.lineTo(-10,8);c.lineTo(0,20);
    c.moveTo(14,-15);c.lineTo(22,2);c.lineTo(10,8);c.lineTo(0,20);c.stroke();
    // Necktie in accent color
    c.fillStyle=rimCol;
    c.beginPath();c.moveTo(-3.5,-12);c.lineTo(3.5,-12);c.lineTo(5,16);c.lineTo(0,26);c.lineTo(-5,16);c.closePath();c.fill();
    if(role==="statesman"){
     // Presidential / diplomatic lapel pin + podium bar
     c.fillStyle="#fde293";c.beginPath();c.arc(-18,4,3.2,0,Math.PI*2);c.fill();
    }else if(role==="economist"){
     // Leather dossier / ledger folder under arm
     c.fillStyle=tint(col("sun"),0.78);c.strokeStyle=rimCol;c.lineWidth=1.2;
     rr(c,dir*18-10,16,22,28,3);c.fill();c.stroke();
    }
    // Clean modern head + sculpted hair contour (NO crown, NO ancient hat!)
    c.fillStyle=bodyFill;c.strokeStyle=rimCol;c.lineWidth=2.3;
    c.beginPath();c.arc(0,-38,17.5,0,Math.PI*2);c.fill();c.stroke();
    // Modern neat side-parted hair silhouette
    c.fillStyle=tint(rimCol,0.38);
    c.beginPath();c.arc(0,-42,17.5,Math.PI*1.08,Math.PI*1.95);
    c.quadraticCurveTo(6,-52,-12,-46);c.closePath();c.fill();
    if(role==="economist"){
     // Editorial round spectacles
     c.strokeStyle="#e6f0fa";c.lineWidth=1.6;
     c.beginPath();c.arc(-6,-37,4.5,0,Math.PI*2);c.arc(6,-37,4.5,0,Math.PI*2);
     c.moveTo(-1.5,-37);c.lineTo(1.5,-37);c.stroke();
    }
   }else{
    // Ancient Chinese / Classical West / STEM silhouettes
    c.fillStyle=bodyFill;c.strokeStyle=rimCol;c.lineWidth=2.4;
    c.beginPath();
    c.moveTo(-40,52);
    c.bezierCurveTo(-44,12,-32,-12,-14,-16);
    c.lineTo(14,-16);
    c.bezierCurveTo(32,-12,44,12,40,52);
    c.closePath();c.fill();c.stroke();
    c.strokeStyle=tint(rimCol,0.58);c.lineWidth=1.8;
    if(role==="cn_general"){
     c.beginPath();c.moveTo(-32,-6);c.lineTo(-44,10);c.lineTo(-34,16);c.moveTo(32,-6);c.lineTo(44,10);c.lineTo(34,16);c.stroke();
     c.beginPath();c.moveTo(-18,4);c.lineTo(18,4);c.moveTo(-22,18);c.lineTo(22,18);c.stroke();
     c.strokeStyle=tint(rimCol,0.92);c.lineWidth=2.8;
     c.beginPath();c.moveTo(dir*36,52);c.lineTo(dir*40,-68);c.stroke();
     c.fillStyle="#fde293";c.beginPath();
     c.moveTo(dir*40,-80);c.lineTo(dir*35,-62);c.lineTo(dir*45,-62);c.closePath();c.fill();
     c.beginPath();c.moveTo(dir*40,-62);c.lineTo(dir*56,-56);c.lineTo(dir*40,-52);c.closePath();c.fill();
    }else if(role==="cn_emperor"){
     c.beginPath();c.moveTo(-16,-14);c.lineTo(0,18);c.lineTo(16,-14);c.stroke();
     c.strokeStyle="#f4ca64";c.lineWidth=2.6;c.beginPath();c.moveTo(-22,26);c.lineTo(22,26);c.stroke();
    }else if(role==="cn_scholar"){
     c.beginPath();c.moveTo(-14,-14);c.lineTo(14,22);c.moveTo(14,-14);c.lineTo(-4,8);c.stroke();
     c.fillStyle=tint(col("sun"),0.75);rr(c,dir*22-6,6,12,32,3);c.fill();
    }else if(role==="cn_minister"){
     c.beginPath();c.moveTo(-14,-14);c.lineTo(0,14);c.lineTo(14,-14);c.stroke();
     c.fillStyle=tint(col("sun"),0.82);c.save();c.translate(dir*20,12);c.rotate(dir*0.26);rr(c,-5,-20,10,34,2);c.fill();c.restore();
    }else if(role==="cn_lady"){
     // Graceful ancient Chinese ruqun (襦裙) crossed collar + flowing silk ribbon
     c.beginPath();c.moveTo(-14,-14);c.lineTo(12,18);c.moveTo(14,-14);c.lineTo(-6,10);c.stroke();
     c.strokeStyle=tint(col("sun"),0.78);c.lineWidth=2.2;
     c.beginPath();c.moveTo(-22,12);c.quadraticCurveTo(0,22,22,12);c.stroke();
    }else if(role==="cn_peasant"){
     // Rustic short commoner tunic + hemp sash (程允亨 / 驿卒李自成 / 乡民)
     c.beginPath();c.moveTo(-12,-14);c.lineTo(10,16);c.moveTo(-26,22);c.lineTo(26,22);c.stroke();
    }else if(role==="west_colonist"){
     // 16th-18th c. European governor/planter ruffled collar + cloak sash (NO Chinese crown!)
     c.strokeStyle=dark?"#dce6f2":"#f8fafc";c.lineWidth=2.4;
     c.beginPath();c.moveTo(-16,-14);c.quadraticCurveTo(0,-4,16,-14);c.stroke();
     c.strokeStyle=tint(rimCol,0.75);c.lineWidth=2.0;
     c.beginPath();c.moveTo(-22,-10);c.lineTo(22,38);c.stroke();
    }else if(role==="west_monarch"||role==="west_general"){
     // European cloak clasp & sash
     c.beginPath();c.moveTo(-24,-10);c.lineTo(24,38);c.stroke();
     c.fillStyle="#f4ca64";c.beginPath();c.arc(0,-8,4.2,0,Math.PI*2);c.fill();
    }else if(role==="scientist"||role==="observer"){
     c.beginPath();c.moveTo(-14,-14);c.lineTo(0,16);c.lineTo(14,-14);c.stroke();
     c.strokeStyle="#6fd3e8";c.lineWidth=2;c.beginPath();c.arc(dir*26,14,10,0,Math.PI*2);c.stroke();
     c.beginPath();c.moveTo(dir*26,14);c.lineTo(dir*26,7);c.moveTo(dir*26,14);c.lineTo(dir*32,14);c.stroke();
    }else{
     // Classical Greek philosopher toga fold
     c.beginPath();c.moveTo(-26,-10);c.quadraticCurveTo(0,18,28,38);c.stroke();
    }

    // Head
    c.fillStyle=bodyFill;c.strokeStyle=rimCol;c.lineWidth=2.4;
    c.beginPath();c.arc(0,-38,17.5,0,Math.PI*2);c.fill();c.stroke();

    // Era-accurate headgear
    if(role==="cn_emperor"){
     c.fillStyle=rimCol;c.fillRect(-28,-60,56,5.5);
     c.fillStyle=bodyFill;c.fillRect(-13,-54.5,26,9.5);
     c.strokeStyle="#f6ca5c";c.lineWidth=1.5;
     for(let bi=-20;bi<=20;bi+=10){c.beginPath();c.moveTo(bi,-54.5);c.lineTo(bi,-43);c.stroke();}
    }else if(role==="cn_general"){
     c.fillStyle=rimCol;c.beginPath();c.arc(0,-42,18.5,Math.PI,0);c.closePath();c.fill();
     c.strokeStyle="#f46c5c";c.lineWidth=3.2;c.lineCap="round";
     c.beginPath();c.moveTo(0,-60);c.quadraticCurveTo(-dir*18,-74,-dir*28,-50);c.stroke();
    }else if(role==="cn_minister"){
     c.fillStyle=bodyFill;c.strokeStyle=rimCol;c.lineWidth=2;
     c.beginPath();c.moveTo(-13,-51);c.lineTo(-9,-70);c.lineTo(9,-70);c.lineTo(13,-51);c.closePath();c.fill();c.stroke();
    }else if(role==="cn_scholar"){
     c.fillStyle=rimCol;rr(c,-10,-64,20,11,4);c.fill();
     c.strokeStyle=tint(rimCol,0.8);c.lineWidth=2;c.beginPath();c.moveTo(-10,-58);c.quadraticCurveTo(-dir*20,-52,-dir*22,-36);c.stroke();
    }else if(role==="cn_lady"){
     // Ancient Chinese lady cloud chignon (云髻) + gold hairpin (发钗)
     c.fillStyle=rimCol;c.beginPath();c.arc(0,-58,10,0,Math.PI*2);c.fill();
     c.beginPath();c.arc(-11,-50,6.5,0,Math.PI*2);c.arc(11,-50,6.5,0,Math.PI*2);c.fill();
     c.strokeStyle="#f4ca64";c.lineWidth=2.2;c.lineCap="round";
     c.beginPath();c.moveTo(-19,-61);c.lineTo(19,-53);c.stroke();
     c.fillStyle="#f4ca64";c.beginPath();c.arc(19,-53,2.8,0,Math.PI*2);c.fill();
    }else if(role==="cn_peasant"){
     // Simple cloth kerchief / rustic topknot cap
     c.fillStyle=tint(rimCol,0.65);c.beginPath();c.arc(0,-43,17.8,Math.PI*1.08,Math.PI*1.92);c.closePath();c.fill();
     c.strokeStyle=rimCol;c.lineWidth=2.0;c.beginPath();c.moveTo(-17,-44);c.lineTo(17,-44);c.stroke();
    }else if(role==="west_colonist"){
     // Wide-brimmed European cavalier / colonial hat with plume
     c.fillStyle=bodyFill;c.strokeStyle=rimCol;c.lineWidth=2.0;
     c.beginPath();c.ellipse(0,-52,27,6,0,0,Math.PI*2);c.fill();c.stroke();
     c.beginPath();c.moveTo(-14,-53);c.lineTo(-10,-68);c.lineTo(10,-68);c.lineTo(14,-53);c.closePath();c.fill();c.stroke();
     c.strokeStyle="#f4ca64";c.lineWidth=2.2;c.beginPath();c.moveTo(10,-62);c.quadraticCurveTo(24,-70,26,-56);c.stroke();
    }else if(role==="west_monarch"){
     // European 3-peak gold crown
     c.fillStyle="#f4ca64";c.strokeStyle=rimCol;c.lineWidth=1.4;
     c.beginPath();c.moveTo(-16,-52);c.lineTo(-18,-68);c.lineTo(-7,-59);c.lineTo(0,-72);c.lineTo(7,-59);c.lineTo(18,-68);c.lineTo(16,-52);c.closePath();c.fill();c.stroke();
    }else if(role==="west_general"){
     // Corinthian crested helmet
     c.fillStyle=rimCol;c.beginPath();c.arc(0,-42,18.5,Math.PI,0);c.closePath();c.fill();
     c.strokeStyle="#f4ca64";c.lineWidth=3.2;c.beginPath();c.arc(0,-46,22,Math.PI*1.15,Math.PI*1.85);c.stroke();
    }
   }
   c.restore();
  };

  const api={
   box,innerBox,actors,slots:activeSlots,panelBox,era:expectedEra||"auto",backdrop:bd,
   render(){return api;},
   slot(name){
    const k=String(name||"center").trim().toLowerCase();
    return activeSlots[k]||activeSlots.center||[640,400];
   },
   actor(id,axOrSlot,ayOrOpts,maybeOpts){
    let ax,ay,ao,slotUsed=null;
    if(typeof axOrSlot==="string"){
     slotUsed=axOrSlot.trim().toLowerCase();
     const sp=activeSlots[slotUsed]||activeSlots.center||[640,400];
     ax=sp[0];ay=sp[1];
     ao=(ayOrOpts&&typeof ayOrOpts==="object")?ayOrOpts:{};
     if(!ao.facing){ao={...ao,facing:slotUsed==="left"?"right":slotUsed==="right"?"left":"right"};}
    }else{
     ax=Number(axOrSlot);ay=Number(ayOrOpts);
     ao=(maybeOpts&&typeof maybeOpts==="object")?maybeOpts:{};
    }
    if(!Number.isFinite(ax)||!Number.isFinite(ay))return null;
    const prog=clamp(ao.progress??1,0,1);
    if(prog<=0.01)return null;
    const sc=(ao.scale??1.0)*(0.86+0.14*prog);
    const rawNm=ao.name!==undefined?String(ao.name).trim():String(id||"").trim();
    const isRawCodeId=/^(?:[a-z]{1,3}\d+|actor\d*|node\d*|char\d*|npc\d*|guest\d*)$/i.test(rawNm);
    if(isRawCodeId){
     _pushSTIssue("raw_actor_id",rawNm,`人物名牌出现裸代码编号"${rawNm}"！请传入有意义的中文称谓（如"路人"、"茶客"），或传 name:"" 隐藏名牌`);
    }
    const nm=isRawCodeId?"":rawNm,sub=String(ao.title||ao.sub||"");
    const role=resolveRole(ao.role,nm||String(id||""),ao.era);
    const ac=col(ao.color||(role==="cn_emperor"||role==="statesman"?"sun":role==="cn_general"?"blue":role==="cn_minister"?"coral":"teal"));
    const status=String(ao.status||"active").trim().toLowerCase();
    const facing=String(ao.facing||"right").trim().toLowerCase();

    // Vertical safe-band check (NEVER chop actor heads or nameplates at bottom caption edge!)
    const minAy=isFull?312:(y0+96),maxAy=isFull?438:(y1-92);
    if(ay<minAy-10||ay>maxAy+14){
     _pushSTIssue("actor_clipped",nm,`人物"${nm}"纵向坐标 y=${Math.round(ay)} 越出安全舞台区 [${minAy}, ${maxAy}]，会导致头冠或名牌被裁切！请改用槽位或设 y∈[360,425]`);
    }
    const clampedAy=clamp(ay,minAy,maxAy);

    // 180-degree Cross-Shot Blocking Consistency Check against Stage 0.3 Continuity Bible!
    const blockingList=Array.isArray(cont.cast_blocking)?cont.cast_blocking:[];
    for(const cb of blockingList){
     if(!cb||typeof cb!=="object")continue;
     const cid=String(cb.id||"").trim().toLowerCase();
     const cname=String(cb.name||"").trim();
     const cals=Array.isArray(cb.aliases)?cb.aliases.map(v=>String(v||"").trim()):[];
     const match=(cid&&String(id).trim().toLowerCase()===cid)||(cname&&nm===cname)||cals.includes(nm);
     if(match&&cb.home_slot){
      const hs=String(cb.home_slot).toLowerCase();
      if(hs==="left"&&ax>660){
       _pushSTIssue("blocking_violation",nm,`跨镜180°轴线冲突：人物"${nm}"在全片连续性圣经中固定站位为左侧(left)，本镜却放在右侧 x=${Math.round(ax)}！请保持在左侧`);
      }else if(hs==="right"&&ax<620&&layoutMode!=="left_panel"){
       _pushSTIssue("blocking_violation",nm,`跨镜180°轴线冲突：人物"${nm}"在全片连续性圣经中固定站位为右侧(right)，本镜却放在左侧 x=${Math.round(ax)}！请保持在右侧`);
      }
     }
    }

    c.save();inkOff++;
    try{
     clipFrame();
     if(ao.spotlight){
      const sp=c.createLinearGradient(ax,y0,ax,clampedAy+66);
      sp.addColorStop(0,tint(ac,0.18*prog));sp.addColorStop(1,"rgba(0,0,0,0)");
      c.fillStyle=sp;c.beginPath();c.moveTo(ax-26,y0);c.lineTo(ax+26,y0);c.lineTo(ax+90,clampedAy+66);c.lineTo(ax-90,clampedAy+66);c.closePath();c.fill();
     }
     drawPortrait(role,ax,clampedAy,sc,ac,facing,status);
     // Clean fallen cross strictly across upper torso (y-52 .. y+24), NEVER covering the nameplate!
     const cp=clamp(ao.crossProgress??(status==="fallen"?1:0),0,1);
     if(cp>0.02){
      const cr=col("coral");
      c.strokeStyle=cr;c.lineWidth=4.8;c.lineCap="round";
      c.shadowColor="rgba(232,72,62,0.72)";c.shadowBlur=8;
      const p1=clamp(cp*2,0,1),p2=clamp(cp*2-1,0,1);
      c.beginPath();c.moveTo(ax-36*sc,clampedAy-48*sc);c.lineTo(lerp(ax-36*sc,ax+36*sc,p1),lerp(clampedAy-48*sc,clampedAy+24*sc,p1));c.stroke();
      if(p2>0.01){
       c.beginPath();c.moveTo(ax+36*sc,clampedAy-48*sc);c.lineTo(lerp(ax+36*sc,ax-36*sc,p2),lerp(clampedAy-48*sc,clampedAy+24*sc,p2));c.stroke();
      }
     }
    }finally{inkOff--;}
    c.restore();

    let boxBottom=clampedAy+58*sc;
    let plateHalfW=52*sc;
    if(nm&&prog>=0.5){
     const ny=Math.min(innerBox[3]-28,clampedAy+74*sc);
     c.save();
     c.font=`700 20px ${FONTS.sans}`;const w1=c.measureText(nm).width;
     c.font=`500 18px ${FONTS.sans}`;const w2=sub?c.measureText(sub).width:0;
     c.restore();
     const pw=Math.max(w1,w2)+28,ph=sub?52:32;
     plateHalfW=Math.max(plateHalfW,pw*0.5);
     boxBottom=ny+ph*0.5;
     c.save();inkOff++;
     try{
      rr(c,ax-pw/2,ny-ph/2,pw,ph,8);
      c.fillStyle=suppressText?standard.palette.paper:(dark?"rgba(9,15,26,0.92)":"rgba(255,252,245,0.95)");c.fill();
      if(!suppressText){c.strokeStyle=tint(status==="fallen"?standard.palette.muted:ac,0.68);c.lineWidth=1.2;c.stroke();}
     }finally{inkOff--;}
     noAvoid=true;
     try{
      text(c,nm,ax,ny-(sub?10:0),20,status==="fallen"?standard.palette.muted:ac,"center","sans",700);
      if(labels.length)labels[labels.length-1].role="map_watermark";
      if(sub){
       text(c,sub,ax,ny+13,18,standard.palette.ink,"center","sans",500);
       if(labels.length)labels[labels.length-1].role="map_watermark";
      }
     }finally{noAvoid=false;}
     c.restore();
    }
    const actorBox=deviceBox(c,ax-plateHalfW,clampedAy-76*sc,ax+plateHalfW,boxBottom);
    stageBoxes.push({kind:"actor",id:String(id),label:nm.slice(0,24),box:actorBox,alpha:prog});
    frameActors.push({id:String(id),name:nm,role,era:expectedEra||"auto",color:String(ao.color||""),x:Math.round(ax),y:Math.round(clampedAy),slot:slotUsed||(ax<520?"left":ax>760?"right":"center"),facing,box:actorBox.map(Math.round)});
    const rec={id,x:ax,y:clampedAy,scale:sc,color:ac,name:nm,box:actorBox};
    actors[id]=rec;
    return rec;
   },
   action(fromId,toId,ao={}){
    const a=actors[fromId],b=actors[toId];
    if(!a||!b)return null;
    const prog=clamp(ao.progress??1,0,1);
    if(prog<=0.01)return null;
    const kind=String(ao.kind||"alliance").trim().toLowerCase();
    const ac=col(ao.color||(kind==="bribe"?"sun":kind==="betray"||kind==="edict"?"coral":kind==="observe"?"teal":"sun"));
    const dx=b.x-a.x,dy=b.y-a.y,len=Math.max(1,Math.hypot(dx,dy));
    const padA=54*a.scale,padB=54*b.scale;
    // Detect any intervening third actor between a and b -> lift arc cleanly HIGH above middle crown!
    const minX=Math.min(a.x,b.x)+70,maxX=Math.max(a.x,b.x)-70;
    const blockingMiddle=Object.values(actors).find(m=>m.id!==fromId&&m.id!==toId&&m.x>minX&&m.x<maxX);
    let sx,sy,ex,ey,mx,my;
    if(blockingMiddle){
     sx=a.x+(dx>=0?22:-22);sy=a.y-72*a.scale;
     ex=b.x-(dx>=0?22:-22);ey=b.y-72*b.scale;
     mx=(sx+ex)*0.5;
     my=Math.max(innerBox[1]+42,Math.min(a.y,b.y,blockingMiddle.y)-188);
    }else{
     sx=a.x+dx/len*padA;sy=a.y-24+dy/len*padA*0.3;
     ex=b.x-dx/len*padB;ey=b.y-24-dy/len*padB*0.3;
     const bend=(ao.curve??-0.24)*len;
     mx=(sx+ex)*0.5-(ey-sy)/len*bend;my=(sy+ey)*0.5+(ex-sx)/len*bend;
    }
    const N=36,pts=[];
    for(let i=0;i<=N;i++){const u=i/N,v=1-u;pts.push([v*v*sx+2*v*u*mx+u*u*ex,v*v*sy+2*v*u*my+u*u*ey]);}
    const maxI=Math.max(2,Math.floor(N*prog));
    c.save();inkOff++;
    try{
     clipFrame();
     c.strokeStyle=tint(ac,0.28);c.lineWidth=9;c.lineCap="round";
     c.beginPath();for(let i=0;i<=maxI;i++){if(i===0)c.moveTo(pts[i][0],pts[i][1]);else c.lineTo(pts[i][0],pts[i][1]);}
     c.stroke();
     c.strokeStyle=ac;c.lineWidth=3.4;
     if(kind==="observe"||kind==="betray")c.setLineDash([9,6]);
     c.beginPath();for(let i=0;i<=maxI;i++){if(i===0)c.moveTo(pts[i][0],pts[i][1]);else c.lineTo(pts[i][0],pts[i][1]);}
     c.stroke();c.setLineDash([]);
     const tip=pts[maxI],prev=pts[Math.max(0,maxI-2)],ang=Math.atan2(tip[1]-prev[1],tip[0]-prev[0]);
     c.fillStyle=ac;c.beginPath();c.moveTo(tip[0],tip[1]);
     c.lineTo(tip[0]-14*Math.cos(ang-0.42),tip[1]-14*Math.sin(ang-0.42));
     c.lineTo(tip[0]-14*Math.cos(ang+0.42),tip[1]-14*Math.sin(ang+0.42));c.closePath();c.fill();
     if(kind==="bribe"){
      for(let gi=0;gi<3;gi++){
       const f=((currentT*0.55+gi/3)%1)*prog;
       const gp=pts[Math.min(maxI,Math.floor(f*N))];
       c.fillStyle="#fde293";c.strokeStyle="#b87d1a";c.lineWidth=1.4;
       c.beginPath();c.moveTo(gp[0]-9,gp[1]+3);c.lineTo(gp[0]-6,gp[1]-5);c.lineTo(gp[0]+6,gp[1]-5);c.lineTo(gp[0]+9,gp[1]+3);c.closePath();c.fill();c.stroke();
      }
     }else if(kind==="betray"&&prog>=0.55){
      const mid=pts[Math.floor(N*0.5)];
      c.strokeStyle=col("coral");c.lineWidth=4;c.lineCap="round";
      c.beginPath();c.moveTo(mid[0]-12,mid[1]-12);c.lineTo(mid[0]+12,mid[1]+12);
      c.moveTo(mid[0]+12,mid[1]-12);c.lineTo(mid[0]-12,mid[1]+12);c.stroke();
     }
    }finally{inkOff--;}
    c.restore();
    if(ao.label&&prog>=0.5){
     const mid=pts[Math.floor(maxI*0.5)];
     const lblY=blockingMiddle?Math.max(innerBox[1]+26,mid[1]-18):(mid[1]-16);
     const lblStr=String(ao.label);
     label(c,lblStr,mid[0],lblY,{size:18,color:ac,side:"above",within:innerBox,pill:true,leader:false});
     if(labels.length){
      labels[labels.length-1].role="map_watermark";
      if(labels[labels.length-1].bounds){
       stageBoxes.push({kind:"action_label",id:"act_"+(++cardSeq),label:lblStr.slice(0,24),box:labels[labels.length-1].bounds,alpha:prog});
      }
     }
    }
    return {mid:pts[Math.floor(N*0.5)]};
   },
   quote(actorId,qText,qo={}){
    const a=actors[actorId];
    if(!a||!qText)return null;
    const prog=clamp(qo.progress??1,0,1);
    if(prog<=0.05)return null;
    const qc=col(qo.color||"sun");
    const qStr=String(qText);
    const maxW=Math.min(300,qo.maxWidth??264);
    const lines=[];let cur="";
    c.save();c.font=`500 18px ${FONTS.sans}`;
    for(const ch of Array.from(qStr)){if(cur&&c.measureText(cur+ch).width>maxW-24){lines.push(cur);cur=ch;}else cur+=ch;}
    if(cur)lines.push(cur);
    const widest=Math.max(...lines.map(l=>c.measureText(l).width));
    c.restore();
    const vis=lines.slice(0,2);
    const pw=Math.min(maxW,widest+28),ph=vis.length*24+18;
    const qx=clamp(a.x,innerBox[0]+pw/2+8,innerBox[2]-pw/2-8);
    // Keep strictly above tallest headgear (y - 108) AND clear of top-left banner when overlapping horizontally!
    let topFloor=innerBox[1]+ph/2+6;
    if(bannerBox&&qx-pw/2<bannerBox[2]+16)topFloor=Math.max(topFloor,bannerBox[3]+ph/2+10);
    const qy=Math.max(topFloor,a.y-106*a.scale-ph/2);
    const qDev=deviceBox(c,qx-pw/2,qy-ph/2,qx+pw/2,qy+ph/2+8);
    stageBoxes.push({kind:"quote",owner:String(actorId),id:"quote_"+(++cardSeq),label:qStr.slice(0,24),box:qDev,alpha:prog});
    c.save();inkOff++;
    try{
     rr(c,qx-pw/2,qy-ph/2,pw,ph,10);
     c.fillStyle=suppressText?standard.palette.paper:(dark?"rgba(12,20,34,0.92)":"rgba(255,253,248,0.96)");c.fill();
     if(!suppressText){
      c.strokeStyle=tint(qc,0.68);c.lineWidth=1.3;c.stroke();
      c.fillStyle=dark?"rgba(12,20,34,0.92)":"rgba(255,253,248,0.96)";
      c.beginPath();c.moveTo(qx-7,qy+ph/2-1);c.lineTo(qx+7,qy+ph/2-1);c.lineTo(qx,qy+ph/2+9);c.closePath();c.fill();
     }
    }finally{inkOff--;}
    noAvoid=true;
    try{
     for(let i=0;i<vis.length;i++){
      const ly=qy-(vis.length-1)*12+i*24;
      text(c,vis[i],qx,ly,18,standard.palette.ink,"center","sans",500);
      if(labels.length)labels[labels.length-1].role="map_watermark";
     }
    }finally{noAvoid=false;}
    c.restore();
    return {x:qx,y:qy,w:pw,h:ph};
   },
  };
  return api;
 }

 // ---- Unified STEM Continuity Helpers: A.verifiedModel() & A.symbolColor() --------------------
 function verifiedModel(){
  const raw=payload&&payload.shot&&payload.shot.verified_model;
  if(!raw)return null;
  if(typeof raw==="object")return raw;
  try{return JSON.parse(String(raw));}catch(e){return null;}
 }
 function symbolColor(symOrId,fallback="blue"){
  const reg=(payload&&payload.shot&&payload.shot.continuity&&payload.shot.continuity.symbol_registry)||[];
  const k=String(symOrId||"").trim().toLowerCase();
  if(k&&Array.isArray(reg)){
   for(const item of reg){
    if(!item||typeof item!=="object")continue;
    const id=String(item.id||"").trim().toLowerCase();
    const sym=String(item.symbol||"").trim().toLowerCase();
    const nm=String(item.name||"").trim().toLowerCase();
    if(k===id||k===sym||k===nm)return col(item.color||fallback);
   }
  }
  return col(fallback);
 }

 const A={W,H,clamp,lerp,smooth,ramp,ease,intersect,proj3d,boundsOf,scene3d,grid,tree,crossOut,heatmap,map,excerpt,compare,drama,verifiedModel,symbolColor,inventoryState,model,modelCurve,modelReadout,line,connector,dot,point,region,text,textBlock,chartPanel,routeLink,glow,beam,wave,guide,bracket,matrix,math,formula,heading,pretty,hairline,glowLine,light,backdrop,readout,label,within,REGION,TAU:Math.PI*2,C:null,theme:"light",
  subject,graphic,movable,placeBox,tint,reveal,stagger,card,container,token,tokens,arrow,connect,path,icon,ICON_NAMES:Object.keys(ICONS),figure,robotArm,axes,bars,plot,timeline,magnifier,camera,layout:strictLayout,LAYOUTS,plane,vector,polygon,angle,brace,ring,segment,dimension};
 // ---- v4: scene record (画面记录), for the review moments only --------------------------------
 // Every component call made by the shot source (A.card, A.arrow, A.figure, …): the source line it was
 // called from (and the helper function, if any), its own drawn box (ink + its text), its label text, and
 // the points it returned (tip, joints, end, mid, …) in canvas pixels. Drawing done with raw ctx calls is
 // grouped by the source line in draw() that drew it (a helper function called from draw counts as one
 // object). Subject-free: reviewers and the author read it to say "line 42 draws X at …; its tip is 230 px
 // from Y". Nothing here judges; checks/relations.py derives relations and regressions from it.
 A.calculation=calculation;
 const SCENE_SKIP=new Set(["clamp","lerp","smooth","ramp","ease","intersect","proj3d","boundsOf","scene3d","inventoryState","model","calculation","pretty","within","subject","graphic","placeBox","tint","reveal","stagger","camera","layout","backdrop"]);
 const SCENE_MAX=90,RAW_MAX=4000;
 let scene=null,sceneDepth=0,lineBase=1,rawGroups=null,rawCount=0;
 function agentFrames(){const out=[];for(const row of String(new Error().stack||'').split('\n')){const m=row.match(/at (\S+) \(eval at setup .*<anonymous>:(\d+):\d+\)\s*$/);if(m)out.push({fn:m[1]==="eval"?"(arrow)":m[1],line:Number(m[2])-lineBase+1});}return out;}
 function unionBox(boxes){let u=null;for(const b of boxes){if(!b)continue;u=u?[Math.min(u[0],b[0]),Math.min(u[1],b[1]),Math.max(u[2],b[2]),Math.max(u[3],b[3])]:b.slice();}return u&&u.map(v=>Math.round(v));}
 function isColor(v){return /^(#|rgba?\(|hsla?\()/.test(v)||(standard&&standard.palette&&v in standard.palette);}
 function sceneText(args){for(const a of args.slice(1)){if(typeof a==="string"&&a.trim()&&!isColor(a))return a.slice(0,32);if(a&&typeof a==="object"&&!Array.isArray(a)){for(const k of ["title","label","text","name"])if(typeof a[k]==="string"&&a[k].trim())return a[k].slice(0,32);}}
  if(Array.isArray(args[1])&&args[1].length&&typeof args[1][0]==="string")return args[1].slice(0,4).join(" ").slice(0,32);return null;}
 function scenePoints(out,tr){const P=v=>Array.isArray(v)&&v.length===2&&v.every(x=>typeof x==="number"&&isFinite(x));
  const dev=v=>{const q=new DOMPoint(v[0],v[1]).matrixTransform(tr);return [Math.round(q.x),Math.round(q.y)];};
  if(!out||typeof out!=="object")return null;if(P(out))return {point:dev(out)};const r={};let n=0;
  for(const [k,v] of Object.entries(out)){if(n>=10)break;if(P(v)){r[k]=dev(v);n++;}else if(Array.isArray(v)&&v.length&&v.length<=8&&v.every(P)){r[k]=v.map(dev);n++;}
   else if(k==="box"&&Array.isArray(v)&&v.length===4&&v.every(x=>typeof x==="number")){const a=dev([v[0],v[1]]),b=dev([v[2],v[3]]);r.box=[Math.min(a[0],b[0]),Math.min(a[1],b[1]),Math.max(a[0],b[0]),Math.max(a[1],b[1])];n++;}}
  return n?r:null;}
 function recorded(name,fn){return function(...args){
  if(!scene||sceneDepth>0)return fn.apply(this,args);
  const c=args[0]&&typeof args[0].getTransform==="function"?args[0]:ctx,tr=c.getTransform(),frames=agentFrames(),i0=ink.length,l0=labels.length;
  sceneDepth++;let out;try{out=fn.apply(this,args);}finally{sceneDepth--;}
  if(scene.length<SCENE_MAX){const text=labels.slice(l0).filter(l=>l.role!=="caption"&&(l.alpha??1)>=.15);
   const pts=scenePoints(out,tr);let bx=unionBox([...ink.slice(i0),...text.map(l=>l.bounds)]);
   // A component that returns its own frame (A.plane): clipped grid lines record their unclipped extent, so trust the frame.
   if(bx&&pts&&pts.box){const f=pts.box;bx=[Math.max(bx[0],f[0]),Math.max(bx[1],f[1]),Math.min(bx[2],f[2]),Math.min(bx[3],f[3])];if(bx[2]<=bx[0]||bx[3]<=bx[1])bx=f.slice();}
   const drawnText=text[0]?String(text[0].text).slice(0,32):null;
   const label=name==="text"||name==="label"?drawnText:sceneText(args)||drawnText;
   scene.push({component:name,line:frames[0]?frames[0].line:null,via:frames.length>1&&frames[0].fn!=="draw"?frames[0].fn:null,
    label,box:bx,points:pts});}
  return out;};}
 function sceneRaw(b){if(!scene||sceneDepth>0||rawCount>=RAW_MAX)return;rawCount++;const f=agentFrames();if(!f.length)return;
  const outer=f[f.length-1],key=f.length>1?(f[f.length-2].fn+"@"+outer.line):("line "+outer.line);
  const g=rawGroups[key]||(rawGroups[key]={component:"raw",line:outer.line,via:f.length>1?f[f.length-2].fn:null,box:null,ops:0,lines:[f[0].line,f[0].line]});
  g.box=unionBox([g.box,b]);g.ops++;g.lines=[Math.min(g.lines[0],f[0].line),Math.max(g.lines[1],f[0].line)];}
 for(const k of Object.keys(A))if(typeof A[k]==="function"&&!SCENE_SKIP.has(k))A[k]=recorded(k,A[k]);
 async function setup(p){payload=p;standard=p.aesthetic;layoutFrames=[];movableOptions.clear();layoutOffsets.clear();stageFit=null;measuringStageFit=false;stageMeasureBoxes=[];stageMeasureSkip=0;stageUsedCamera=false;instrument(ctx);A.C=standard.palette;A.theme=standard.theme||"light";guideImage=new Image();guideImage.src=p.brand_sprite;await guideImage.decode();
  calculationFactory=p.shot.calculation_source?new Function('"use strict";'+p.shot.calculation_source+';return buildModel;')():null;
  {const probe=new Function('"use strict";return new Error().stack;')();const m=String(probe).match(/<anonymous>:(\d+):\d+/);lineBase=m?Number(m[1]):1;}
  const built=new Function('"use strict";'+p.source+';return [draw,typeof KEY_FRAMES==="undefined"?null:KEY_FRAMES];')();artist=built[0];keyFrames=built[1] ?? p.shot.board_key_frames ?? null;await document.fonts.ready;}
 function wrapSubtitle(value,size,language,maxWidth){
  ctx.font=String(size)+'px "PingFang SC","Noto Sans CJK SC",sans-serif';
  const tokens=language==='en'?String(value).trim().split(/\s+/):Array.from(String(value));
  const lines=[];let line='';
  for(const token of tokens){
   const candidate=line+(language==='en'&&line?' ':'')+token;
   if(line&&ctx.measureText(candidate).width>maxWidth){lines.push(line);line=token;}else line=candidate;
  }
  if(line)lines.push(line);
  return lines;
 }
 function captionAt(t){inkOff++;try{captionDraw(t);}finally{inkOff--;}}
 function captionDraw(t){
  const active=payload.shot.captions.filter(c=>t>=c.start&&t<c.end);
  if(!active.length)return;
  const cap=active[0],bounds=standard.composition.caption_bounds,maxWidth=Math.min(1120,bounds[2]-bounds[0]);
  const zhSize=standard.type.caption_zh,enSize=standard.type.caption_en,zhLine=zhSize+8,enLine=enSize+5;
  const zh=wrapSubtitle(pangu(pretty(cap.zh)),zhSize,'zh',maxWidth),en=wrapSubtitle(pretty(cap.en),enSize,'en',maxWidth);
  const height=zh.length*zhLine+10+en.length*enLine;
  const widest=(lines,size,wt=400)=>{ctx.font=`${wt} ${size}px ${FONTS.sans}`;return Math.max(0,...lines.map(row=>ctx.measureText(row).width));};
  const zhWidth=widest(zh,zhSize,500),enWidth=widest(en,enSize,400);
  captionLayout={languages:['zh','en'],zh_lines:zh.length,en_lines:en.length,
   zh_width:zhWidth,en_width:enWidth,
   zh_size:zhSize,en_size:enSize,standard_id:standard.id,
   overlap:active.length>1,overflow:zh.length>2||en.length>2||height>bounds[3]-bounds[1]||zhWidth>maxWidth||enWidth>maxWidth};
  const a=clamp(Math.min(1,(t-cap.start)*5,(cap.end-t)*5));
  ctx.save();ctx.globalAlpha=a;
  // Caption band fades in from the scene so a backdrop gradient has no seam.
  const band=ctx.createLinearGradient(0,555,0,600),deep=standard.palette.paper_deep||standard.palette.paper;
  band.addColorStop(0,deep+'00');band.addColorStop(1,deep+'F0');ctx.fillStyle=band;if(regionScan)quiet(()=>ctx.fillRect(0,555,W,H-555));else ctx.fillRect(0,555,W,H-555);
  const hg=ctx.createLinearGradient(bounds[0],0,bounds[2],0);
  const hairCol=standard.palette.hair||(standard.palette.muted+'33');
  hg.addColorStop(0,'transparent');hg.addColorStop(0.15,hairCol);hg.addColorStop(0.85,hairCol);hg.addColorStop(1,'transparent');
  ctx.fillStyle=hg;if(regionScan)quiet(()=>ctx.fillRect(bounds[0],574,bounds[2]-bounds[0],1));else ctx.fillRect(bounds[0],574,bounds[2]-bounds[0],1);
  let y=bounds[1]+(bounds[3]-bounds[1]-height)/2+zhLine/2;
  captionText=true;try{
  for(const row of zh){text(ctx,row,W/2,y,zhSize,standard.palette.ink,'center','sans',500);labels[labels.length-1].role='caption';labels[labels.length-1].language='zh';y+=zhLine;}
  y+=10+(enLine-zhLine)/2;
  for(const row of en){text(ctx,row,W/2,y,enSize,standard.palette.muted,'center','sans',400);labels[labels.length-1].role='caption';labels[labels.length-1].language='en';y+=enLine;}
  }finally{captionText=false;}
  ctx.restore();
 }
 function drawAt(t,subtitles=true,record=false){
  frameCalculation=null;
  if(regionScan&&!suppressText){frameRegions=[];frameInk=[];frameOverflow=null;}
  labels=[];cardBoxes=[];containerBoxes=[];stageBoxes=[];spatioTemporalIssues=[];frameActors=[];frameRawBoxes=[];frameMapDrawn=false;frameMapElements=0;cardSeq=0;noAvoid=false;captionLayout=null;headingDrawn=false;lastHeading=null;checks=[];ink=[];pathBox=null;currentT=t;geometry=Object.create(null);modelSnapshots=Object.create(null);modelBindings=Object.create(null);scene=record?[]:null;rawGroups=record?{}:null;rawCount=0;
  prims=record?[]:null;primArcs=null;primFull=false;
  ctx.setTransform(1,0,0,1,0,0);ctx.globalAlpha=1;ctx.shadowBlur=0;ctx.fillStyle=standard.palette.paper;inkOff++;ctx.fillRect(0,0,W,H);inkOff--;
  ctx.save();
  if(stageFit&&stageFit.applied){
   ctx.setTransform(stageFit.scale,0,0,stageFit.scale,stageFit.tx,stageFit.ty);
  }
  const state=artist(ctx,t,payload.shot.duration,A)||{};
  if(frameMapDrawn&&frameMapElements===0){
   _pushSTIssue("empty_map_frame","A.map","A.map 画面中没有任何可见城邑、路线或疆域！请使用 fitPlaces 或检查相机经纬度范围，避免镜头落入空黑水域");
  }
  ctx.restore();
  guardHeadingBand();
  ctx.setTransform(1,0,0,1,0,0);ctx.globalAlpha=1;ctx.shadowBlur=0;
  let stray=[];if(tracking&&!regionScan){measureSubjects();stray=orphans();}
  if(subtitles)captionAt(t);
  if(regionScan)return suppressText || layoutProbe ? [] : regionConflicts(t);
  let record_=null;if(scene){record_={objects:[...scene,...Object.values(rawGroups).sort((a,b)=>a.line-b.line).slice(0,40)],raw_attributed:rawCount,truncated:rawCount>=RAW_MAX||scene.length>=SCENE_MAX};}
  scene=null;rawGroups=null;
  return {seconds:t,labels,map_drawn:frameMapDrawn,card_boxes:cardBoxes,container_boxes:containerBoxes,stage_boxes:stageBoxes,spatio_temporal_issues:spatioTemporalIssues,frame_actors:frameActors,frame_raw_boxes:frameRawBoxes,caption_layout:captionLayout,state,checks,orphans:stray,...(frameCalculation?{calculation_model:frameCalculation.id}:{}),...(Object.keys(geometry).length?{geometry}:{}),...(Object.keys(modelSnapshots).length?{models:modelSnapshots,model_bindings:modelBindings}:{}),...(record_?{scene:record_}:{}),...(prims?{primitives:prims}:{})};
 }
 // Underlay probe: redraw without glyphs, then measure drawn edges (outlines,
 // lines, arrows) inside each visible scene label's ink box. Flat fills and
 // smooth gradients have few edges; strokes crossing the text have many.
 function measureUnderlayFromCanvas(observed){
  const rows=[];
  for(const label of observed.labels){
   if(label.role==='caption'||label.role==='map_watermark'||label.alpha<.15)continue;
   const [x0,y0,x1,y1]=label.bounds.map(Math.round),w=Math.min(W,x1)-Math.max(0,x0),h=Math.min(H,y1)-Math.max(0,y0);
   if(w<4||h<4)continue;
   const d=ctx.getImageData(Math.max(0,x0),Math.max(0,y0),w,h).data,L=i=>.299*d[i]+.587*d[i+1]+.114*d[i+2];
   let edges=0;
   for(let y=0;y<h-1;y++)for(let x=0;x<w-1;x++){const i=(y*w+x)*4;if(Math.abs(L(i)-L(i+4))>36||Math.abs(L(i)-L(i+w*4))>36)edges++;}
   // Median relative luminance (WCAG) of what is drawn behind the label.
   const lin=v=>{v/=255;return v<=.04045?v/12.92:((v+.055)/1.055)**2.4;},lum=[];
   for(let i=0;i<d.length;i+=4)lum.push(.2126*lin(d[i])+.7152*lin(d[i+1])+.0722*lin(d[i+2]));
   lum.sort((p,q)=>p-q);
   // Masking probe: a line that reaches the label from both opposite sides (crossing
   // the outer strip all the way) but leaves no edge anywhere near the label was
   // painted over by a backing box or halo.
   const band=(bx0,by0,bx1,by1,across)=>{
    const X0=Math.max(0,Math.round(bx0)),Y0=Math.max(0,Math.round(by0)),X1=Math.min(W,Math.round(bx1)),Y1=Math.min(H,Math.round(by1)),bw=X1-X0,bh=Y1-Y0;
    if(bw<4||bh<4)return {cover:0,count:0,pts:[]};
    const e=ctx.getImageData(X0,Y0,bw,bh).data,Lm=i=>.299*e[i]+.587*e[i+1]+.114*e[i+2],hit=new Uint8Array(across?bw:bh);let count=0;const pts=[];
    for(let y=0;y<bh-1;y++)for(let x=0;x<bw-1;x++){const i=(y*bw+x)*4;if(Math.abs(Lm(i)-Lm(i+4))>36||Math.abs(Lm(i)-Lm(i+bw*4))>36){count++;hit[across?x:y]=1;if(pts.length<1500)pts.push([X0+x,Y0+y]);}}
    return {cover:hit.reduce((a,b)=>a+b,0)/Math.max(1,(across?bw:bh)-1),count,pts};
   };
   // Same line on both sides (smoke v5 11-05: a vector entering on the left and a grid line on the right were read as one
   // masked line, 44 versions blocked with no backing box at all). Lines through one point from each side; a masked line
   // has many edge points of both strips within 2 px of it.
   // span: the strip length along the masked direction; the line must run along at least half of it in both strips
   // (a line crossing the strip at an angle only touches a few pixels of it: smoke v5 s1, a steep vector above the label
   // and a shallow one below were paired as one "masked" line). horizontal: the strips are left/right of the label.
   const collinear=(A,B,span,gapA,gapB,horizontal)=>{
    if(A.length<6||B.length<6)return false;
    const pick=(P,n)=>{const out=[];for(let k=0;k<n;k++)out.push(P[Math.floor((k+.5)*P.length/n)]);return out;};
    const need=span*.5;
    for(const p of pick(A,24))for(const q of pick(B,24)){
     const dx=q[0]-p[0],dy=q[1]-p[1],len=Math.hypot(dx,dy);if(len<8)continue;
     if(horizontal?Math.abs(dx)<Math.abs(dy):Math.abs(dy)<Math.abs(dx))continue;   // the line must run toward the label
     const on=P=>P.filter(r=>Math.abs((r[0]-p[0])*dy-(r[1]-p[1])*dx)/len<=2);
     const major=r=>Math.round(Math.abs(dx)>=Math.abs(dy)?r[0]:r[1]);
     const a=on(A),bb=on(B);
     if(new Set(a.map(major)).size<need||new Set(bb.map(major)).size<need)continue;
     // A backing box or halo cuts the line close to the label and about equally on both sides. A line that fades
     // under a translucent fill (smoke v5 11-05 s1: a grid line under the parallelogram) stops wherever the fill starts.
     const ga=Math.min(...a.map(gapA)),gb=Math.min(...bb.map(gapB));
     if(Math.max(ga,gb)<=40&&Math.abs(ga-gb)<=10)return true;
    }
    return false;
   };
   // Backing boxes are often far wider than the glyphs, so look up to 60 px out.
   const P0=6,P1=60,near=band(x0-P0,y0-P0,x1+P0,y1+P0,true).count;
   const L_=band(x0-P1,y0,x0-P0,y1,true),R_=band(x1+P0,y0,x1+P1,y1,true),T_=band(x0,y0-P1,x1,y0-P0,false),B_=band(x0,y1+P0,x1,y1+P1,false);
   const masks=label.role==='scene3d_pill'?false:(near<4&&((L_.cover>=.25&&R_.cover>=.25&&collinear(L_.pts,R_.pts,P1-P0,r=>x0-r[0],r=>r[0]-x1,true))||(T_.cover>=.25&&B_.cover>=.25&&collinear(T_.pts,B_.pts,P1-P0,r=>y0-r[1],r=>r[1]-y1,false))));
   rows.push({text:label.text,bounds:label.bounds,edge_pixels:edges,edge_fraction:edges/((w-1)*(h-1)),masks_graphics:masks,
    source_line:label.source_line,object_id:label.object_id,
    color:label.color,alpha:label.alpha,background_luminance:lum[lum.length>>1]});
  }
  return rows;
 }
 function underlay(t){
  suppressText=true;let observed;try{observed=drawAt(t,false);}finally{suppressText=false;}
  return measureUnderlayFromCanvas(observed);
 }
 // Combined single-pass probe: draws once with suppressText=true & bandGuard=false,
 // measures heading/caption bands, applies guardHeadingBand() for masked underlay parity,
 // and computes label underlay from the already-drawn canvas (avoids a full 2nd drawAt).
 function underlayAndBands(t){
  suppressText=true;bandGuard=false;
  let observed,bandsOut;
  try{
   observed=drawAt(t,false);
   bandsOut={heading:headingBand(),caption:captionBand()};
   bandGuard=true;
   guardHeadingBand();
  }finally{suppressText=false;bandGuard=true;}
  return {underlay:measureUnderlayFromCanvas(observed),bands:bandsOut};
 }
 window.__measureLayoutFrames=measureLayoutFrames;
 window.__resolveMovableLayout=resolveMovableLayout;
 window.__hasMovableLayout=()=>/\bmovable\b/.test(payload.source);
 window.__sceneRegionCheck=(start,end,fps)=>{
  const issues=new Map();
  tracking=true;
  regionScan=true;
  try {
   for(let frame=start;frame<end;frame++) {
    for(const row of drawAt(frame/fps,true)) {
     const key=JSON.stringify([row.kind,...row.collision_key]);
     if(!issues.has(key)) issues.set(key,row);
    }
   }
   return [...issues.values()];
  } finally {
   regionScan=false;
   tracking=false;
   frameRegions=null;
   frameInk=null;
   frameOverflow=null;
  }
 };
 function computeStageFit(sampleTimes){
  stageFit=null;
  const dur=Number(payload?.shot?.duration||4);
  const times=Array.isArray(sampleTimes)&&sampleTimes.length?sampleTimes:[0.1,0.28,0.46,0.64,0.82,0.95].map(q=>dur*q);
  let minX=Infinity,minY=Infinity,maxX=-Infinity,maxY=-Infinity;
  let sawHeading=false;
  const addBox=b=>{
   if(!b||b.length<4||!b.every(Number.isFinite))return;
   if(b[2]<=b[0]&&b[3]<=b[1])return;
   minX=Math.min(minX,b[0]);minY=Math.min(minY,b[1]);maxX=Math.max(maxX,b[2]);maxY=Math.max(maxY,b[3]);
  };
  const prevTrack=tracking,prevGuard=bandGuard;
  tracking=true;bandGuard=false;measuringStageFit=true;stageUsedCamera=false;
  try{
   for(const t of times){
    stageMeasureBoxes=[];
    const st=drawAt(t,false,false);
    if(headingDrawn)sawHeading=true;
    for(const b of stageMeasureBoxes)addBox(b);
    for(const l of (st.labels||[])){
     if(l.isHeading||l.role==="caption"||(l.alpha??1)<.15)continue;
     addBox(l.bounds);
    }
   }
  }finally{
   measuringStageFit=false;stageMeasureBoxes=[];tracking=prevTrack;bandGuard=prevGuard;
  }
  if(stageUsedCamera)return {applied:false,skipped:"camera"};
  if(!Number.isFinite(minX)||!Number.isFinite(minY))return {applied:false,reason:"empty"};
  const sb=standard.composition.scene_bounds||[64,48,1216,544];
  const safeX0=sb[0],safeY0=sawHeading?Math.max(sb[1],REGION.stage[1]+8):sb[1],safeX1=sb[2],safeY1=sb[3];
  const safeW=safeX1-safeX0,safeH=safeY1-safeY0;
  const rawBounds=[Math.round(minX),Math.round(minY),Math.round(maxX),Math.round(maxY)];
  const sceneW=maxX-minX,sceneH=maxY-minY;
  const over=minX<safeX0-2||minY<safeY0-2||maxX>safeX1+2||maxY>safeY1+2;
  if(!over)return {applied:false,rawBounds};
  if(sceneW<=1||sceneH<=1||sceneW>W*2.5||sceneH>H*2.5)return {applied:false,skipped:"unbounded",rawBounds};
  const rawScale=Math.min(1,safeW/sceneW,safeH/sceneH);
  const scale=Math.max(0.55,Math.round(rawScale*1000)/1000);
  const cx=(minX+maxX)/2,cy=(minY+maxY)/2;
  let tx=cx-cx*scale,ty=cy-cy*scale;
  if(sceneW*scale>=safeW-2){
   tx=(safeX0+safeX1)/2-cx*scale;
  }else{
   const lx=minX*scale+tx,rx=maxX*scale+tx;
   if(lx<safeX0)tx+=safeX0-lx;
   else if(rx>safeX1)tx-=rx-safeX1;
  }
  if(sceneH*scale>=safeH-2){
   ty=(safeY0+safeY1)/2-cy*scale;
  }else{
   const ty0=minY*scale+ty,by0=maxY*scale+ty;
   if(ty0<safeY0)ty+=safeY0-ty0;
   else if(by0>safeY1)ty-=by0-safeY1;
  }
  // 标题栏防裁切底线：绝不允许适配后的画面顶部侵入标题带（safeY0 以上会被 guardHeadingBand 直接切掉）
  if(sawHeading&&minY*scale+ty<safeY0){
   ty=safeY0-minY*scale;
  }
  tx=Math.round(tx*10)/10;ty=Math.round(ty*10)/10;
  const fittedBounds=[
   Math.round(minX*scale+tx),Math.round(minY*scale+ty),
   Math.round(maxX*scale+tx),Math.round(maxY*scale+ty),
  ];
  stageFit={applied:true,scale,tx,ty,rawBounds,fittedBounds};
  return stageFit;
 }
 window.__computeStageFit=computeStageFit;
 window.__setStageFit=f=>{stageFit=f&&f.applied?f:null;};
 window.__mathCheck=src=>{mathUnknown=[];const b=mathLayout(mathParse(String(src)),32,'#203247');return {unknown:[...new Set(mathUnknown)],w:b.w,a:b.a,d:b.d,plain:plainMath(src)};};window.__keyFrames=()=>keyFrames;window.__directorInk=inkMap;window.__textUnderlay=underlay;window.__sceneBands=sceneBands;window.__underlayAndBands=underlayAndBands;window.__headingBand=t=>sceneBands(t).heading;window.__captionBand=t=>sceneBands(t).caption;window.__setupDirector=setup;window.__directorState=(t,subtitles=true,record=false)=>{tracking=true;try{return drawAt(t,subtitles,record);}finally{tracking=false;}};window.__sceneRecord=true;window.__directorFrame=(t,subtitles=true)=>{tracking=false;drawAt(t,subtitles);return cv.toDataURL('image/jpeg',.94).split(',')[1];};window.__directorKeyframe=(t,runPixel=false)=>{tracking=true;let st;try{st=drawAt(t,true,true);}finally{tracking=false;}const frame=cv.toDataURL('image/jpeg',.94).split(',')[1];const visual=window.__directorFrame(t,false);const ink=inkMap(t);const px=runPixel?underlayAndBands(t):{underlay:null,bands:null};return {frame,visual,state:st,ink,underlay:px.underlay,bands:px.bands};};
})();
