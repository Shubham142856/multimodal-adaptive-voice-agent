'use strict';
/* The light forms. One WebGL2 canvas behind the page. Three kinds of thing stand in it:
   core   an assistant: thousands of points on a form made from the measurements of its voice
   head   the person who is calling
   stream the sound that travels between them, through four rings
   Everything that moves is moved by the recorded speech: 14 bands of sound, 25 times a second. */
const TAU = Math.PI * 2, clamp = (x, a = 0, b = 1) => Math.min(b, Math.max(a, x)), lerp = (a, b, t) => a + (b - a) * t, smooth = (a, b, x) => { x = clamp((x - a) / (b - a)); return x * x * (3 - 2 * x); };
const Stage = (() => {
  let gl, cv, ready = false, P = {}, V = {}, W = 1, H = 1, dpr = 1, lost = false, seed = 11;
  const R = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
  const HEADER = `#version 300 es
precision highp float; precision highp int; uniform vec2 uWH; uniform float uT,uD,uDark,uGain; out vec4 vC;
void put(vec2 px,float z,float size,vec3 c,float b){ gl_Position=vec4(px.x/uWH.x*2.-1.,1.-px.y/uWH.y*2.,0.,1.); gl_PointSize=clamp(size*uD,1.,40.); b=clamp(b*uGain,0.,1.6); vC=uDark>.5?vec4(c*b,0.):vec4(c*min(b,1.),min(b,1.)); if(b<.012) gl_Position=vec4(9.,9.,0.,1.); }
vec3 ry(vec3 p,float a){float c=cos(a),s=sin(a);return vec3(c*p.x+s*p.z,p.y,-s*p.x+c*p.z);} vec3 rx(vec3 p,float a){float c=cos(a),s=sin(a);return vec3(p.x,c*p.y-s*p.z,s*p.y+c*p.z);} vec3 rz(vec3 p,float a){float c=cos(a),s=sin(a);return vec3(c*p.x-s*p.y,s*p.x+c*p.y,p.z);}
`;
  const FS = `#version 300 es
precision highp float; in vec4 vC; uniform float uDark; out vec4 o; void main(){ vec2 q=gl_PointCoord*2.-1.; float r=dot(q,q); if(r>1.) discard; float a=smoothstep(1.,.30,r); if(uDark>.5){ vec3 c=min(vC.rgb*a,1.); o=vec4(c,max(c.r,max(c.g,c.b))); } else o=vC*a; }`;
  const CORE = HEADER + `
layout(location=0) in vec4 a; layout(location=1) in vec2 k; uniform vec4 uC,uS,uE; uniform float uB[14],uL; uniform vec3 uCol,uHi;
/* uC: centre, radius, turn. uS: lobes, depth of the lobes, fuzz, how far it has formed. uE: pitch, warmth, twist, touch */
void main(){ vec3 d=a.xyz,p,n; float rn=a.w,b,sz=1.,hot=0.; vec3 c=uCol;
  if(k.y<.5){ float u=clamp(.5+.5*d.y,0.,1.)*12.999; int i=int(u); float e=mix(uB[i],uB[i+1],fract(u)); float ph=atan(d.z,d.x),la=asin(clamp(d.y,-1.,1.)),cl=cos(la);
    float sig=cl*cl*sin(uS.x*ph+la*uE.z*2.)+.45*sin(la*4.+ph*2.)*cl; float f=1.+.35*uE.x;
    float w=sin(d.y*15.*f-uT*7.+sin(d.x*5.+uT*2.)*1.3)*.5+sin(d.x*12.*f+uT*6.+d.z*7.)*.30+sin(d.z*19.*f-uT*9.+d.y*8.)*.20;
    float r=1.+uS.y*sig+e*(.10+.20*w)+uE.w*.05*sin(d.y*9.-uT*5.)+uS.z*(rn-.5)*.34; p=d*r; n=normalize(d-vec3(-d.z,0.,d.x)*uS.y*uS.x*.55*cos(uS.x*ph+la*uE.z*2.)*cl); hot=clamp(max(w,0.)*e*1.5+max(r-1.12,0.)*1.3,0.,1.); b=1.; sz=1.; }
  else if(k.y<1.5){ float s=.05+.27*pow(rn,.6); p=d*s*(1.+uL*.85); n=vec3(0.,0.,1.); b=.55+uL*.7; hot=.35+uL*.5; sz=.9; }
  else { float ring=floor(k.x*3.),g=fract(k.x*3.)*6.28318,rr=1.34+.13*ring+uL*.06; p=vec3(cos(g),0.,sin(g))*rr; p=rz(rx(p,.35+ring*.95),.5-ring*.62); float run=pow(fract(k.x*3.*(1.+ring)-uT*(.05+.05*ring)*(1.+uL*1.5)),9.); b=.13+run*(.75+uL*.8); n=vec3(0.,0.,1.); hot=run*.6; sz=.85; }
  p=rx(ry(p,uC.w),.30); n=rx(ry(n,uC.w),.30);
  float go=smoothstep(0.,1.,clamp(uS.w*1.55-rn*.55,0.,1.)); vec3 far=vec3(d.x*3.2+(rn-.5)*2.,(d.z*1.6-.2)+sin(rn*40.)*.3,d.y*2.); p=mix(far,p,go);
  float s=6./max(6.-p.z,.8); if(k.y<.5){ float nz=n.z,rim=pow(1.-min(abs(nz),1.),2.3),li=max(dot(n,normalize(vec3(-.55,.62,.56))),0.); b=nz<-.08?.05+.09*rim:.11+.62*li*li+.50*rim; b+=hot*.9; if(uDark<.5) b=nz<-.08?.07:.24+.60*(1.-li)*.9+rim*.25+hot*.5; }
  b*=mix(.0,1.,go)*(.85+.15*go); c=mix(c,uHi,clamp(hot*.85,0.,1.));
  float size=(.62+uC.z*.0098)*sz*s*(1.+hot*.45); put(uC.xy+vec2(p.x,-p.y)*uC.z*s,p.z,size,c,b); }`;
  const HEAD = HEADER + `
layout(location=0) in vec3 a; layout(location=1) in vec4 nn; layout(location=2) in vec2 k; uniform vec4 uC; uniform float uL,uF; uniform vec3 uCol,uHi;
void main(){ vec3 n=nn.xyz*2.-1.,q=a; float A=uL; q.y-=k.x*A*.095; q.x-=k.x*A*.02; float t=uC.w+sin(uT*.5)*.05,bb=sin(uT*.7)*.02+A*.015; q=rx(ry(q,t),bb); n=rx(ry(n,t),bb);
  float go=smoothstep(0.,1.,clamp(uF*1.6-k.y*.6,0.,1.)),rim=pow(max(1.-abs(n.z),0.),2.),li=max(dot(n,normalize(vec3(.85,.10,.45))),0.),bk=max(dot(n,normalize(vec3(-.8,.5,.1))),0.);
  float b=n.z<-.12?0.:(.05+li*li*(.62+A*.9)+rim*.34+bk*.18); if(uDark<.5) b=n.z<-.12?0.:(.14+.55*pow(1.-li,1.5)*.6+rim*.45+li*A*.7); b*=smoothstep(-1.66,-1.0,a.y+a.x*.25)*go; vec3 c=mix(uHi,uCol,clamp(li*(.45+A*.9)+.12,0.,1.)); q=mix(q+vec3(-1.5,(k.y-.5)*3.,0.),q,go);
  float s=10./max(10.-q.z,1.); put(uC.xy+vec2(q.x,-q.y)*uC.z*s,q.z,(.60+uC.z*.0078)*s,c,b); }`;
  const STREAM = HEADER + `
uniform vec4 uX; uniform float uA[32],uB2[32],uG[4],uF,uF2; uniform vec3 cA,cB,cBase; uniform int uN,uLines;
float am(float u){ float f=clamp(u*30.-uF2,0.,30.); int i=int(f); return mix(uA[i],uA[i+1],fract(f)); } float bm(float u){ float f=clamp(u*30.-uF2,0.,30.); int i=int(f); return mix(uB2[i],uB2[i+1],fract(f)); }
/* uX: start x, end x, middle y, height */
void main(){ int id=gl_VertexID; float L=uX.y-uX.x; if(id<uN){ int per=uN/uLines; float u=(float(id%per)+.5)/float(per),s=float(id/per)/float(uLines-1); float A=am(u),Z=bm(1.-u),E=A+Z,e=smoothstep(0.,.09,u)*smoothstep(1.,.91,u);
    float ph=u*17.-uT*2.6*(Z>A?-1.:1.)+s*2.4,h=sin(ph)*.55+sin(u*41.-uT*6.+s*7.)*.30*E+sin(u*7.+uT*1.1-s*3.)*.25; float am_=(.10+E*.95)*e; vec3 c=mix(cBase,cA,clamp(A*2.4,0.,1.)); c=mix(c,cB,clamp(Z*2.4,0.,1.)); float b=(.16+E*.80)*(.55+.45*sin(s*6.28+u*9.))*smoothstep(u-.02,u+.10,uF*1.1); put(vec2(uX.x+u*L,uX.z-h*am_*(1.-.35*s)*uX.w-(s-.5)*uX.w*.22*(.3+E)*e),0.,.9+uX.w*.007+E*.5,c,b); return; }
  int g=(id-uN)/200,j=(id-uN)%200; float a=float(j)/200.*6.28318,on=uG[g],r=uX.w*.80*(1.+on*.10); float x=uX.x+L*(float(g)+.5)/4.; float b=(.16+on*.95)*smoothstep(float(g)*.2,float(g)*.2+.2,uF); put(vec2(x+cos(a)*r*.30,uX.z+sin(a)*r),0.,1.+uX.w*.006+on*.5,mix(cBase,g==0?cA:cB,clamp(on*1.3,0.,1.)),b*(cos(a)<0.?.55:1.)); }`;
  const GLOWV = `#version 300 es
precision highp float; uniform vec2 uWH; uniform vec4 uC; out vec2 q; void main(){ int j=gl_VertexID; q=vec2(j==1||j==3?1.:-1.,j>1?1.:-1.); vec2 p=uC.xy+q*uC.z; gl_Position=vec4(p.x/uWH.x*2.-1.,1.-p.y/uWH.y*2.,0.,1.); }`, GLOWF = `#version 300 es
precision highp float; in vec2 q; uniform vec3 uCol; uniform vec4 uC; uniform float uDark; out vec4 o; void main(){ float r=dot(q,q); if(r>1.) discard; float k=(1.-r)*(1.-r)*(1.-r)*uC.w; float n=fract(sin(dot(gl_FragCoord.xy,vec2(12.9898,78.233)))*43758.5453)-.5; vec3 c=uCol*k+n/255.; o=vec4(max(c,0.),uDark>.5?max(c.r,max(c.g,c.b)):k); }`;
  function make(vs, fs) { const p = gl.createProgram(); for (const [t, s] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) { const h = gl.createShader(t); gl.shaderSource(h, s); gl.compileShader(h); if (!gl.getShaderParameter(h, gl.COMPILE_STATUS) && !gl.isContextLost()) throw Error(gl.getShaderInfoLog(h)); gl.attachShader(p, h); } gl.linkProgram(p); if (!gl.getProgramParameter(p, gl.LINK_STATUS) && !gl.isContextLost()) throw Error(gl.getProgramInfoLog(p)); const m = {}; return { p, u: n => n in m ? m[n] : m[n] = gl.getUniformLocation(p, n) }; }
  function vao(...list) { const v = gl.createVertexArray(); gl.bindVertexArray(v); list.forEach(([d, n, type, nrm], i) => { gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer()); gl.bufferData(gl.ARRAY_BUFFER, d, gl.STATIC_DRAW); gl.enableVertexAttribArray(i); gl.vertexAttribPointer(i, n, type, !!nrm, 0, 0); }); gl.bindVertexArray(null); return v; }
  /* four ways to lay points on a ball: a sunflower, ribs, rings, and the folded faces of an icosahedron */
  function weave(kind, n) {
    const o = []; if (kind === 0) for (let i = 0; i < n; i++) { const y = 1 - 2 * (i + .5) / n, r = Math.sqrt(1 - y * y), a = i * 2.39996323; o.push([Math.cos(a) * r, y, Math.sin(a) * r]); }
    else if (kind === 1) { const ribs = 48, per = n / ribs | 0; for (let i = 0; i < ribs; i++) for (let j = 0; j < per; j++) { const la = Math.asin(1 - 2 * (j + .5) / per) * .97, a = (i + .35 * Math.sin(la * 2)) / ribs * TAU; o.push([Math.cos(a) * Math.cos(la), Math.sin(la), Math.sin(a) * Math.cos(la)]); } }
    else if (kind === 2) { const rings = 42; for (let i = 0; i < rings; i++) { const la = ((i + .5) / rings - .5) * Math.PI, m = Math.max(4, Math.round(n / rings * 1.57 * Math.cos(la))); for (let j = 0; j < m; j++) { const a = j / m * TAU; o.push([Math.cos(a) * Math.cos(la), Math.sin(la), Math.sin(a) * Math.cos(la)]); } } }
    else { const t = (1 + Math.sqrt(5)) / 2, v = [[-1, t, 0], [1, t, 0], [-1, -t, 0], [1, -t, 0], [0, -1, t], [0, 1, t], [0, -1, -t], [0, 1, -t], [t, 0, -1], [t, 0, 1], [-t, 0, -1], [-t, 0, 1]], f = [[0, 11, 5], [0, 5, 1], [0, 1, 7], [0, 7, 10], [0, 10, 11], [1, 5, 9], [5, 11, 4], [11, 10, 2], [10, 7, 6], [7, 1, 8], [3, 9, 4], [3, 4, 2], [3, 2, 6], [3, 6, 8], [3, 8, 9], [4, 9, 5], [2, 4, 11], [6, 2, 10], [8, 6, 7], [9, 8, 1]], m = Math.round(Math.sqrt(n / 10)); for (const [a, b, c] of f) for (let i = 0; i < m; i++) for (let j = 0; j < m - i; j++) { const u = (i + .33) / m, w = (j + .33) / m, q = [0, 1, 2].map(x => v[a][x] * (1 - u - w) + v[b][x] * u + v[c][x] * w), l = Math.hypot(...q); o.push(q.map(x => x / l)); } }
    return o;
  }
  const CN = {};
  function core(kind, size) { const key = kind + size; if (V[key]) return V[key]; const n = size === 'l' ? 9000 : 4200, pts = weave(kind, n), A = [], K = []; for (const p of pts) { A.push(...p, R()); K.push(0, 0); } for (let i = 0; i < n * .07; i++) { const y = R() * 2 - 1, r = Math.sqrt(1 - y * y), a = R() * TAU; A.push(Math.cos(a) * r, y, Math.sin(a) * r, R()); K.push(0, 1); } const m = n * .09 | 0; for (let i = 0; i < m; i++) { A.push(0, 1, 0, R()); K.push(i / m, 2); } CN[key] = K.length / 2; return V[key] = vao([new Float32Array(A), 4, gl.FLOAT], [new Float32Array(K), 2, gl.FLOAT]); }
  function head() {
    if (V.head) return V.head; const raw = (s, T) => { const b = atob(s), u = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) u[i] = b.charCodeAt(i); return new T(u.buffer); }, pv = raw(PERSON.v, Int16Array), Q = raw(PERSON.q, Uint16Array), N = new Float32Array(pv.length), T = [], A = [], v = i => [pv[i * 3] / 8000, pv[i * 3 + 1] / 8000, pv[i * 3 + 2] / 8000], norm = a => { const l = Math.hypot(...a) || 1; return a.map(q => q / l); }; let sum = 0;
    for (let i = 0; i < Q.length; i += 4) for (const t of [[Q[i], Q[i + 1], Q[i + 2]], [Q[i], Q[i + 2], Q[i + 3]]]) { const [a, b, c] = t.map(v), d = b.map((q, j) => q - a[j]), e = c.map((q, j) => q - a[j]), n = [d[1] * e[2] - d[2] * e[1], d[2] * e[0] - d[0] * e[2], d[0] * e[1] - d[1] * e[0]], s = Math.hypot(...n); if (s < 1e-9) continue; t.forEach(j => { for (let z = 0; z < 3; z++) N[j * 3 + z] += n[z]; }); T.push(t); A.push(sum += s); }
    let f = 0; for (let i = 0; i < pv.length; i += 3) if (pv[i] > 6400 && Math.abs(pv[i + 2]) < 1500) f += N[i]; const sg = f < 0 ? -1 : 1, n = 15000, p = new Float32Array(n * 3), c = new Uint8Array(n * 4), k = new Float32Array(n * 2), st = (a, b, x) => smooth(0, 1, (x - a) / (b - a));
    for (let i = 0; i < n;) { const r = R() * sum; let lo = 0, hi = A.length - 1; while (lo < hi) { const m = lo + hi >> 1; A[m] < r ? lo = m + 1 : hi = m; } let a = R(), b = R(); if (a + b > 1) { a = 1 - a; b = 1 - b; } const t = T[lo], w = [1 - a - b, a, b], q = [0, 0, 0], m = [0, 0, 0]; for (let j = 0; j < 3; j++) { const x = v(t[j]), y = norm([N[t[j] * 3], N[t[j] * 3 + 1], N[t[j] * 3 + 2]]); for (let z = 0; z < 3; z++) { q[z] += x[z] * w[j]; m[z] += y[z] * w[j] * sg; } } if (q[1] < -1.9) continue; p.set(q, i * 3); norm(m).forEach((x, z) => c[i * 4 + z] = (x * .5 + .5) * 255); k[i * 2] = st(-.47, -.60, q[1]) * st(-.15, .42, q[0]) * st(-1.42, -.98, q[1]); k[i * 2 + 1] = R(); i++; }
    CN.head = n; return V.head = vao([p, 3, gl.FLOAT], [c, 4, gl.UNSIGNED_BYTE, true], [k, 2, gl.FLOAT]);
  }
  function build() { V = {}; P = { core: make(CORE, FS), head: make(HEAD, FS), stream: make(STREAM, FS), glow: make(GLOWV, GLOWF) }; V.none = gl.createVertexArray(); ready = true; }
  function start(c) { cv = c; gl = cv.getContext('webgl2', { antialias: false, alpha: true, premultipliedAlpha: true, powerPreference: 'high-performance' }); if (!gl) return false; build(); cv.addEventListener('webglcontextlost', e => { e.preventDefault(); lost = true; }); cv.addEventListener('webglcontextrestored', () => { build(); lost = false; }); return true; }
  function size(w, h, d) { if (!gl) return; W = w; H = h; dpr = d; cv.width = Math.round(w * d); cv.height = Math.round(h * d); }
  function use(p, T, dark, gain) { gl.useProgram(p.p); gl.uniform2f(p.u('uWH'), W, H); gl.uniform1f(p.u('uT'), T); gl.uniform1f(p.u('uD'), dpr); gl.uniform1f(p.u('uDark'), dark); gl.uniform1f(p.u('uGain'), gain); }
  function draw(list, T, dark) {
    if (!ready || lost) return; gl.viewport(0, 0, cv.width, cv.height); gl.clearColor(0, 0, 0, 0); gl.clear(gl.COLOR_BUFFER_BIT); gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, dark ? gl.ONE : gl.ONE_MINUS_SRC_ALPHA);
    const see = list.filter(o => o.t === 'stream' || (o.r > 3 && o.y > -o.r * 2 && o.y < H + o.r * 2 && o.x > -o.r * 2 && o.x < W + o.r * 2)); gl.bindVertexArray(V.none);
    for (const o of see) if (o.glow) { const p = P.glow; use(p, T, dark, 1); gl.uniform4f(p.u('uC'), o.x, o.y, o.r * 2.3, o.glow * (dark ? 1 : .55) * (o.form ?? 1)); gl.uniform3f(p.u('uCol'), ...o.col); gl.drawArrays(gl.TRIANGLE_STRIP, 0, 4); }
    for (const o of see) {
      if (o.t === 'core') { const p = P.core, s = o.r > 84 ? 'l' : 's'; gl.bindVertexArray(core(o.kind, s)); use(p, T, dark, o.gain ?? 1); gl.uniform4f(p.u('uC'), o.x, o.y, o.r, o.turn); gl.uniform4f(p.u('uS'), o.lobes, o.depth, o.fuzz, o.form); gl.uniform4f(p.u('uE'), o.pitch, o.warm, o.twist, o.touch || 0); gl.uniform1fv(p.u('uB[0]'), o.bands); gl.uniform1f(p.u('uL'), o.loud); gl.uniform3f(p.u('uCol'), ...o.col); gl.uniform3f(p.u('uHi'), ...o.hi); gl.drawArrays(gl.POINTS, 0, CN[o.kind + s]); }
      else if (o.t === 'head') { const p = P.head; gl.bindVertexArray(head()); use(p, T, dark, o.gain ?? 1.2); gl.uniform4f(p.u('uC'), o.x, o.y, o.r, o.turn); gl.uniform1f(p.u('uL'), o.loud); gl.uniform1f(p.u('uF'), o.form); gl.uniform3f(p.u('uCol'), ...o.col); gl.uniform3f(p.u('uHi'), ...o.hi); gl.drawArrays(gl.POINTS, 0, Math.round(CN.head * (o.r < 70 ? .6 : 1))); }
      else { const p = P.stream, lines = 26, n = lines * Math.round(clamp((o.x1 - o.x0) / 3.2, 60, 230)); gl.bindVertexArray(V.none); use(p, T, dark, 1.1); gl.uniform4f(p.u('uX'), o.x0, o.x1, o.y, o.h); gl.uniform1fv(p.u('uA[0]'), o.a); gl.uniform1fv(p.u('uB2[0]'), o.b); gl.uniform1fv(p.u('uG[0]'), o.gates); gl.uniform1f(p.u('uF'), o.form); gl.uniform1f(p.u('uF2'), o.step); gl.uniform3f(p.u('cA'), ...o.ca); gl.uniform3f(p.u('cB'), ...o.cb); gl.uniform3f(p.u('cBase'), ...o.base); gl.uniform1i(p.u('uN'), n); gl.uniform1i(p.u('uLines'), lines); gl.drawArrays(gl.POINTS, 0, n + 800); }
    }
  }
  return { start, size, draw, get ok() { return ready && !lost; } };
})();
