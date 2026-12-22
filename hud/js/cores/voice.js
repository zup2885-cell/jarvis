'use strict';
/* <<core:voice */
/* 晨光 · particle voice core (added locally for the user's own skin, not part of upstream Jarvis).
   A sphere of fine particles with a voice ring round it, in the manner of film AIs.
   idle = the sphere breathes slowly; listening = it tightens and ripples with the mic level;
   thinking = particles swirl in bands and the ring spins up; speaking = the surface throws spikes and the ring
   becomes a circular waveform, both driven by the voice. Everything eases, nothing jumps. */
SKCORES.voice = function () {
  const TAU = Math.PI * 2, lite = typeof small !== 'undefined' && small;
  const grp = new THREE.Group(); grp.name = 'voiceCore'; scene.add(grp);
  const tilt = new THREE.Group(); grp.add(tilt);
  const rng = skSeeded(20261214);
  /* desktop orb: the canvas is see-through, so a point must carry its own brightness as alpha (not 1.0, which would paint black discs) */
  const SOFT = window.JV_ORB ? SK_SOFT_F.replace('gl_FragColor=vec4(vC*vA*k,1.0);', 'vec3 c=vC*vA*k*3.4; gl_FragColor=vec4(c,min(1.0,max(c.r,max(c.g,c.b))));') : SK_SOFT_F;
  const XTRA = window.JV_ORB ? { premultipliedAlpha: true } : undefined;
  const COOL = [0.66, 0.84, 1.0], WARM = [1.0, 0.82, 0.55];
  const FU = { uTime: { value: 0 }, uPixel: U.uPixel, uFade: { value: 0 }, uZoomP: { value: 1 }, uVib: { value: 0 }, uMic: { value: 0 },
    uThink: { value: 0 }, uSpin: { value: 0 }, uBeat: { value: 0 }, uAmp: { value: 0.03 }, uR: { value: 0.8 },
    uCool: { value: new THREE.Vector3(...COOL) }, uWarm: { value: new THREE.Vector3(...WARM) } };

  /* ---- 1. the sphere: points on a Fibonacci sphere, pushed along the normal by layered waves ---- */
  { const N = lite ? 14000 : 30000, d = new Float32Array(N * 3), r = new Float32Array(N), pos = new Float32Array(N * 3);
    const g1 = Math.PI * (3 - Math.sqrt(5));
    for (let i = 0; i < N; i++) { const y = 1 - (i + 0.5) / N * 2, q = Math.sqrt(1 - y * y), a = i * g1;
      d.set([Math.cos(a) * q, y, Math.sin(a) * q], i * 3); r[i] = rng(); }
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    g.setAttribute('aP', new THREE.BufferAttribute(d, 3)); g.setAttribute('aR', new THREE.BufferAttribute(r, 1));
    g.boundingSphere = new THREE.Sphere(new THREE.Vector3(), 3);
    const m = skAdd(FU, `uniform float uTime,uPixel,uFade,uZoomP,uVib,uMic,uThink,uSpin,uAmp,uR; uniform vec3 uCool,uWarm;
      attribute vec3 aP; attribute float aR; varying vec3 vC; varying float vA;
      void main(){
        float sw=uSpin*(1.0+aP.y*uThink*1.6), cs=cos(sw), sn=sin(sw);
        vec3 p=vec3(aP.x*cs-aP.z*sn, aP.y, aP.x*sn+aP.z*cs);
        float n=sin(dot(p,vec3(3.1,2.3,1.7))*2.0+uTime*0.6)*0.5+sin(dot(p,vec3(-1.3,4.1,2.9))*3.0-uTime*0.9)*0.3+sin(dot(p,vec3(5.3,-2.2,3.7))*5.0+uTime*1.7)*0.2;
        float band=sin(p.y*16.0-uTime*8.0)*sin(atan(p.z,p.x)*6.0+uTime*2.0);
        float spike=pow(max(n,0.0),3.0);
        float grain=fract(sin(aR*91.7+floor(uTime*14.0)*1.31)*43758.5);
        float rr=uR*(1.0-uThink*0.10)+n*(uAmp+uMic*0.05)+band*(uVib*0.06+uMic*0.03)+spike*uVib*0.44+(aR-0.5)*(0.012+uVib*0.07+uMic*0.02)+(grain-0.5)*uVib*0.035;
        float scan=smoothstep(0.10,0.0,abs(p.y-sin(uTime*0.7)))+0.6*smoothstep(0.05,0.0,abs(p.y+cos(uTime*0.45)*0.9));
        float lat=smoothstep(0.86,1.0,abs(sin(p.y*22.0)))*0.5+smoothstep(0.93,1.0,abs(sin(atan(p.z,p.x)*12.0)))*0.35;
        rr+=uThink*0.03*sin(p.y*40.0+uTime*6.0);
        vec4 mv=modelViewMatrix*vec4(p*rr,1.0); gl_Position=projectionMatrix*mv;
        float face=normalize(normalMatrix*p).z;
        float k=clamp(n*0.7+0.25+uVib*0.35+spike*uVib,0.0,1.0);
        gl_PointSize=(1.5+aR*1.3+spike*uVib*2.6+k*0.6+scan*1.4+grain*uVib*2.2)*uPixel*(6.4/-mv.z)*uZoomP;
        vC=mix(mix(uCool,uWarm,k*k),vec3(0.55,0.95,1.0),clamp(scan*0.7+lat*0.5,0.0,1.0));
        vA=(0.30+0.60*k+spike*uVib*0.6+scan*0.55+lat*(0.16+uThink*0.2)+grain*uVib*0.5)*(0.22+0.78*smoothstep(-0.35,1.0,face))*uFade*(0.82+0.18*sin(uTime*2.4+aR*40.0));
      }`, SOFT, XTRA);
    const pts = new THREE.Points(g, m); pts.renderOrder = 901; tilt.add(pts); }

  /* ---- 2. the voice ring: three thin circles; while speaking the outer ones become a circular waveform ---- */
  const ring = new THREE.Group(); grp.add(ring);
  { const PER = lite ? 900 : 1600, L = 3, N = PER * L, a = new Float32Array(N * 2), pos = new Float32Array(N * 3); let n = 0;
    for (let l = 0; l < L; l++) for (let i = 0; i < PER; i++, n++) a.set([i / PER * TAU, l], n * 2);
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('aA', new THREE.BufferAttribute(a, 2));
    g.boundingSphere = new THREE.Sphere(new THREE.Vector3(), 4);
    const m = skAdd(FU, `uniform float uTime,uPixel,uFade,uZoomP,uVib,uMic,uThink; uniform vec3 uCool,uWarm; attribute vec2 aA; varying vec3 vC; varying float vA;
      void main(){ float a=aA.x, l=aA.y;
        float bars=(0.5+0.5*sin(a*48.0+uTime*13.0))*abs(sin(a*7.0-uTime*3.0))*abs(sin(a*3.0+uTime*1.3));
        float lev=uVib*0.22+uMic*0.10;
        float r=1.16+l*0.05+bars*lev*(0.35+l*0.55)+uThink*0.02*sin(a*10.0+uTime*5.0+l);
        float y=bars*lev*0.02*(l-1.0);
        vec4 mv=modelViewMatrix*vec4(cos(a)*r,y,sin(a)*r,1.0); gl_Position=projectionMatrix*mv;
        gl_PointSize=(1.3+bars*lev*5.0)*uPixel*(6.4/-mv.z)*uZoomP;
        float dash=l<0.5?1.0:step(0.5,fract(a*(l<1.5?18.0:60.0)/6.28318+uTime*0.02*(l<1.5?1.0:-1.0)));
        vC=mix(uCool,uWarm,clamp(bars*lev*5.0+(l>1.5?0.25:0.0),0.0,1.0));
        vA=(0.34+0.26*(2.0-l)*0.5+bars*lev*3.0)*dash*uFade; }`, SOFT, XTRA);
    const pts = new THREE.Points(g, m); pts.renderOrder = 902; ring.add(pts); }

  /* ---- 2b. spray: while it speaks, grains leave the surface along the same swells that make the spikes, and fade ---- */
  { const N = lite ? 3500 : 9000, d = new Float32Array(N * 3), r = new Float32Array(N * 2), pos = new Float32Array(N * 3);
    for (let i = 0; i < N; i++) { const y = rng() * 2 - 1, q = Math.sqrt(1 - y * y), a = rng() * TAU;
      d.set([Math.cos(a) * q, y, Math.sin(a) * q], i * 3); r.set([rng(), rng()], i * 2); }
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    g.setAttribute('aP', new THREE.BufferAttribute(d, 3)); g.setAttribute('aQ', new THREE.BufferAttribute(r, 2));
    g.boundingSphere = new THREE.Sphere(new THREE.Vector3(), 5);
    const m = skAdd(FU, `uniform float uTime,uPixel,uFade,uZoomP,uVib,uMic,uThink,uSpin,uR; uniform vec3 uCool,uWarm;
      attribute vec3 aP; attribute vec2 aQ; varying vec3 vC; varying float vA;
      void main(){
        float cs=cos(uSpin), sn=sin(uSpin); vec3 p=vec3(aP.x*cs-aP.z*sn, aP.y, aP.x*sn+aP.z*cs);
        float n=sin(dot(p,vec3(3.1,2.3,1.7))*2.0+uTime*0.6)*0.5+sin(dot(p,vec3(-1.3,4.1,2.9))*3.0-uTime*0.9)*0.3+sin(dot(p,vec3(5.3,-2.2,3.7))*5.0+uTime*1.7)*0.2;
        float life=fract(uTime*(0.28+aQ.y*0.5)+aQ.x);
        float drive=uVib+uMic*0.25+uThink*0.12;
        float reach=life*(0.18+aQ.y*0.95)*(0.30+drive*0.9);
        vec3 swirl=vec3(-p.z,0.0,p.x)*life*life*0.35*(aQ.x-0.3);
        vec4 mv=modelViewMatrix*vec4(p*(uR+max(n,0.0)*0.12+reach)+swirl,1.0); gl_Position=projectionMatrix*mv;
        float born=smoothstep(0.0,0.08,life)*pow(1.0-life,1.8);
        gl_PointSize=(0.8+aQ.y*1.9)*(1.0-life*0.5)*uPixel*(6.4/-mv.z)*uZoomP;
        vC=mix(uWarm,vec3(0.55,0.92,1.0),life);
        vA=born*(0.08+0.92*smoothstep(-0.15,0.5,n))*clamp(drive*1.5,0.0,1.0)*uFade*(0.6+0.4*sin(uTime*9.0+aQ.x*60.0)); }`, SOFT, XTRA);
    const pts = new THREE.Points(g, m); pts.renderOrder = 903; tilt.add(pts); }

  /* ---- 2c. instrument arcs: two broken rings on their own axes, turning against each other ---- */
  const arcs = new THREE.Group(); grp.add(arcs);
  { const PER = lite ? 500 : 900, L = 2, N = PER * L, a = new Float32Array(N * 2), pos = new Float32Array(N * 3); let n = 0;
    for (let l = 0; l < L; l++) for (let i = 0; i < PER; i++, n++) a.set([i / PER * TAU, l], n * 2);
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('aA', new THREE.BufferAttribute(a, 2));
    g.boundingSphere = new THREE.Sphere(new THREE.Vector3(), 5);
    const m = skAdd(FU, `uniform float uTime,uPixel,uFade,uZoomP,uVib,uThink; uniform vec3 uCool; attribute vec2 aA; varying vec3 vC; varying float vA;
      void main(){ float l=aA.y, dir=l<0.5?1.0:-1.0, a=aA.x+uTime*(0.10+uThink*0.9+uVib*0.25)*dir;
        float r=1.42+l*0.16+uVib*0.03*sin(aA.x*5.0+uTime*7.0);
        vec3 q=vec3(cos(a)*r,0.0,sin(a)*r);
        float tl=l<0.5?0.9:-0.7, ct=cos(tl), stt=sin(tl); q=vec3(q.x, -q.z*stt, q.z*ct);
        vec4 mv=modelViewMatrix*vec4(q,1.0); gl_Position=projectionMatrix*mv;
        float seg=step(0.42,fract(aA.x*(l<0.5?3.0:5.0)/6.28318))*step(0.3,fract(aA.x*(l<0.5?48.0:72.0)/6.28318));
        float head=pow(fract(aA.x/6.28318*(l<0.5?3.0:5.0)),6.0);
        gl_PointSize=(1.3+head*2.8)*uPixel*(6.4/-mv.z)*uZoomP;
        vC=mix(uCool,vec3(0.5,0.95,1.0),0.6); vA=(0.30+head*0.9+uVib*0.3+uThink*0.3)*seg*uFade; }`, SOFT, XTRA);
    const pts = new THREE.Points(g, m); pts.renderOrder = 902; arcs.add(pts); }

  /* ---- 2d. instrument layer (the "tech" look): a wire shell of latitude and longitude lines, a dial of tick marks with a
     sweeping highlight, shock rings that leave the surface with the voice, three satellites with trails, an axis beam ---- */
  const TECH = [0.45, 0.95, 1.0];
  const mk = (n, stride, fill, vs, parent, order) => { const a = new Float32Array(n * stride), pos = new Float32Array(n * 3);
    for (let i = 0; i < n; i++) a.set(fill(i), i * stride);
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    g.setAttribute('aA', new THREE.BufferAttribute(a, stride)); g.boundingSphere = new THREE.Sphere(new THREE.Vector3(), 6);
    const pts = new THREE.Points(g, skAdd(FU, vs, SOFT, XTRA)); pts.renderOrder = order; parent.add(pts); return pts; };
  const HEAD = 'uniform float uTime,uPixel,uFade,uZoomP,uVib,uMic,uThink,uSpin,uR,uBeat; varying vec3 vC; varying float vA; const vec3 TECH=vec3(' + TECH.join(',') + ');';
  /* wire shell */
  { const LAT = 9, LON = 14, PER = lite ? 150 : 260, N = (LAT + LON) * PER;
    mk(N, 3, i => { const l = Math.floor(i / PER), u = (i % PER) / PER; return l < LAT ? [0, (l + 1) / (LAT + 1), u] : [1, (l - LAT) / LON, u]; },
      HEAD + `attribute vec3 aA; void main(){
        float th, ph; if(aA.x<0.5){ th=aA.y*3.14159; ph=aA.z*6.28318; } else { ph=aA.y*6.28318; th=aA.z*3.14159; }
        float sp=-uSpin*0.7; vec3 p=vec3(sin(th)*cos(ph+sp), cos(th), sin(th)*sin(ph+sp));
        float R=uR*(1.30+uBeat*0.03+uVib*0.05);
        vec4 mv=modelViewMatrix*vec4(p*R,1.0); gl_Position=projectionMatrix*mv;
        float face=normalize(normalMatrix*p).z;
        float scan=smoothstep(0.16,0.0,abs(p.y-sin(uTime*0.9)*1.05));
        float dash=step(0.35,fract(aA.z*(aA.x<0.5?40.0:24.0)+uTime*0.15));
        gl_PointSize=(1.7+scan*2.4)*uPixel*(6.4/-mv.z)*uZoomP; vC=mix(TECH,vec3(1.0),scan*0.6);
        vA=(0.30+uThink*0.35+uVib*0.30+uMic*0.15+scan*0.9)*dash*(0.30+0.70*smoothstep(-0.3,0.9,face))*uFade; }`, tilt, 904); }
  /* dial + shock rings share the ring's plane */
  const hud = new THREE.Group(); grp.add(hud);
  { const T = 120, PT = 10, N = T * PT;
    mk(N, 3, i => { const k = Math.floor(i / PT); return [k / T * TAU, (i % PT) / (PT - 1), k % 10 === 0 ? 1 : k % 5 === 0 ? 0.5 : 0]; },
      HEAD + `attribute vec3 aA; void main(){ float a=aA.x+uTime*0.05, len=0.035+aA.z*0.09;
        float r=1.86+aA.y*len+uBeat*0.012;
        vec4 mv=modelViewMatrix*vec4(cos(a)*r,0.0,sin(a)*r,1.0); gl_Position=projectionMatrix*mv;
        float sweep=pow(max(0.0,cos(aA.x-uTime*(0.9+uThink*2.5))*0.5+0.5),10.0);
        float seg=step(0.12,fract(aA.x/6.28318*4.0-0.03));
        gl_PointSize=(1.9+aA.z*1.0+sweep*2.2)*uPixel*(6.4/-mv.z)*uZoomP; vC=mix(TECH,vec3(1.0,0.95,0.8),sweep);
        vA=(0.50+aA.z*0.35+sweep*1.2+uVib*0.4+uThink*0.3)*seg*uFade; }`, hud, 902);
    const W = 3, PW = lite ? 300 : 520;
    mk(W * PW, 2, i => [(i % PW) / PW * TAU, Math.floor(i / PW)],
      HEAD + `attribute vec2 aA; void main(){ float ph=fract(uTime*(0.38+uVib*0.25)+aA.y/3.0);
        float r=uR*(1.05+ph*1.25);
        vec4 mv=modelViewMatrix*vec4(cos(aA.x)*r,0.0,sin(aA.x)*r,1.0); gl_Position=projectionMatrix*mv;
        gl_PointSize=(2.6-ph*0.9)*uPixel*(6.4/-mv.z)*uZoomP; vC=mix(vec3(1.0),TECH,ph);
        vA=pow(1.0-ph,1.6)*clamp(uVib*2.2+uMic*1.0+uBeat*0.25+0.10,0.0,1.0)*uFade; }`, hud, 902); }
  /* satellites with trails, each on its own tilted orbit */
  { const S = 3, TR = lite ? 50 : 90;
    mk(S * TR, 2, i => [Math.floor(i / TR), (i % TR) / TR],
      HEAD + `attribute vec2 aA; void main(){ float l=aA.x, tr=aA.y;
        float a=uTime*(0.9+l*0.35)*(l<1.5?1.0:-1.0)*(1.0+uThink*1.5)+l*2.1-tr*0.9*(l<1.5?1.0:-1.0);
        float r=1.52+l*0.13; vec3 q=vec3(cos(a)*r,0.0,sin(a)*r);
        float tl=0.5+l*0.75, ct=cos(tl), st=sin(tl); q=vec3(q.x*ct-q.y*st, q.x*st+q.y*ct, q.z);
        vec4 mv=modelViewMatrix*vec4(q,1.0); gl_Position=projectionMatrix*mv;
        gl_PointSize=(tr<0.02?7.0:3.2*(1.0-tr)+0.6)*uPixel*(6.4/-mv.z)*uZoomP; vC=mix(vec3(1.0),TECH,min(1.0,tr*3.0));
        vA=pow(1.0-tr,1.5)*(0.95+uVib*0.5+uThink*0.3)*uFade; }`, grp, 905); }
  /* axis beam: pulses travel out of both poles */
  { const N = lite ? 260 : 460;
    mk(N, 2, i => [(i / (N - 1)) * 2 - 1, rng()],
      HEAD + `attribute vec2 aA; void main(){ float y=aA.x*2.3; float out=abs(y);
        vec4 mv=modelViewMatrix*vec4((aA.y-0.5)*0.012,y,0.0,1.0); gl_Position=projectionMatrix*mv;
        float pulse=pow(fract(out*0.9-uTime*(0.7+uVib*0.8)),8.0);
        gl_PointSize=(1.6+pulse*3.4)*uPixel*(6.4/-mv.z)*uZoomP; vC=mix(TECH,vec3(1.0),pulse);
        vA=smoothstep(uR*0.95,uR*1.15,out)*(1.0-smoothstep(1.5,2.3,out))*(0.30+pulse*(0.9+uVib*0.8)+uThink*0.2)*uFade; }`, tilt, 904); }

  /* ---- 3. dust: a sparse halo on tilted orbits ---- */
  const dust = new THREE.Group(); grp.add(dust);
  { const N = lite ? 500 : 1100, a = new Float32Array(N * 4), pos = new Float32Array(N * 3);
    for (let i = 0; i < N; i++) a.set([rng() * TAU, 1.3 + rng() * rng() * 1.3, (rng() - 0.5) * 1.1, rng()], i * 4);
    const g = new THREE.BufferGeometry(); g.setAttribute('position', new THREE.BufferAttribute(pos, 3)); g.setAttribute('aD', new THREE.BufferAttribute(a, 4));
    g.boundingSphere = new THREE.Sphere(new THREE.Vector3(), 5);
    const m = skAdd(FU, `uniform float uTime,uPixel,uFade,uZoomP,uVib; uniform vec3 uCool,uWarm; attribute vec4 aD; varying vec3 vC; varying float vA;
      void main(){ float a=aD.x+uTime*(0.05+aD.w*0.07)/aD.y, r=aD.y*(1.0+uVib*0.04*sin(uTime*5.0+aD.w*30.0));
        vec4 mv=modelViewMatrix*vec4(cos(a)*r,aD.z*(0.3+0.7*sin(a*0.5+aD.w*6.0)),sin(a)*r,1.0); gl_Position=projectionMatrix*mv;
        gl_PointSize=(0.9+aD.w*1.6)*uPixel*(6.4/-mv.z)*uZoomP;
        vC=mix(uCool,uWarm,step(0.8,aD.w)); vA=(0.10+0.25*aD.w)*uFade*(0.6+0.4*sin(uTime*1.5+aD.w*50.0)); }`, SOFT, XTRA);
    const pts = new THREE.Points(g, m); pts.renderOrder = 900; dust.add(pts); }

  /* ---- 4. the light inside ---- */
  const glowT = (() => { const c = document.createElement('canvas'); c.width = c.height = 128; const x = c.getContext('2d');
    const gr = x.createRadialGradient(64, 64, 0, 64, 64, 64); gr.addColorStop(0, 'rgba(255,255,255,1)'); gr.addColorStop(0.25, 'rgba(255,255,255,.45)');
    gr.addColorStop(0.6, 'rgba(255,255,255,.10)'); gr.addColorStop(1, 'rgba(255,255,255,0)'); x.fillStyle = gr; x.fillRect(0, 0, 128, 128);
    return new THREE.CanvasTexture(c); })();
  const glow = new THREE.Sprite(new THREE.SpriteMaterial({ map: glowT, color: new THREE.Color(...WARM), transparent: true, depthWrite: false, depthTest: false, blending: THREE.AdditiveBlending }));
  glow.renderOrder = 899; grp.add(glow);

  let mic = 0;
  const onMsg = (m) => { const e = skEvent(m); if (e && e.k === 'level') mic = Math.max(mic, e.v);
    if (m && m.type === 'mood' && MOODS[m.emotion]) { mood = MOODS[m.emotion]; moodK = Math.min(1, (m.intensity || 0) / 2.5); moodAt = t; flutter = Math.max(flutter, 0.6); }
    if (window.JV_ORB && m && m.type === 'orb_show') fade = 0; };          /* desktop orb: gather out of nothing each time it is called */

  const ctl = skControl();
  let beatT = 0, beatHz = 0.85, beat = 0;
  /* alive: it breathes, its attention drifts, now and then a shiver runs over it, and its colour and pulse follow
     Jarvis's own mood (the service sends {type:'mood'} after each exchange; it fades back to calm by itself) */
  const MOODS = { calm: [COOL, WARM, 0, 0], warm: [[0.78, 0.86, 1.0], [1.0, 0.78, 0.50], 0.05, 0.1], happy: [[0.80, 0.90, 1.0], [1.0, 0.86, 0.45], 0.25, 0.25],
    playful: [[0.72, 0.92, 1.0], [1.0, 0.80, 0.62], 0.30, 0.2], curious: [[0.60, 0.92, 1.0], [0.92, 0.90, 0.70], 0.15, 0.1], tender: [[0.80, 0.82, 1.0], [1.0, 0.76, 0.66], -0.08, 0.05],
    flustered: [[0.86, 0.80, 1.0], [1.0, 0.70, 0.66], 0.35, 0.05], anxious: [[0.62, 0.78, 1.0], [0.86, 0.84, 0.92], 0.40, -0.05], guarded: [[0.56, 0.70, 0.95], [0.80, 0.82, 0.90], 0.0, -0.15],
    sad: [[0.50, 0.66, 0.96], [0.70, 0.78, 0.95], -0.22, -0.25], hurt: [[0.54, 0.64, 0.98], [0.78, 0.74, 0.96], -0.12, -0.2], annoyed: [[0.70, 0.74, 1.0], [1.0, 0.62, 0.46], 0.22, 0.0] };
  let mood = MOODS.calm, moodK = 0, moodAt = -1e9, bright = 0, breath = 0, flutter = 0, nextFlutter = 5 + rng() * 6, lookX = 0, lookY = 0;
  let t = 0, fade = 0, spin = 0, spinSp = 0.06, think = 0, amp = 0.03, rad = 0.8, vibS = 0, micS = 0, ringSp = 0.05, ringA = 0;
  return {
    msg: onMsg,
    frame(dt) {
      dt = Math.min(dt, 0.1); const st = typeof state === 'string' ? state : 'idle', vib = st === 'speaking' ? U.uVib.value : 0;
      t += dt; fade = Math.min(1, fade + dt / 0.9); mic *= Math.pow(0.12, dt);
      vibS = skEase(vibS, vib, 0.0008, dt); micS = skEase(micS, st === 'listening' ? Math.min(1, 0.25 + mic) : 0, 0.02, dt);
      think = skEase(think, st === 'thinking' ? 1 : 0, 0.08, dt);
      amp = skEase(amp, st === 'speaking' ? 0.07 : st === 'thinking' ? 0.02 : st === 'listening' ? 0.04 : 0.03 + 0.012 * Math.sin(t * 0.8), 0.1, dt);
      rad = skEase(rad, st === 'listening' ? 0.74 : st === 'speaking' ? 0.84 : 0.8, 0.1, dt);
      spinSp = skEase(spinSp, st === 'thinking' ? 0.9 : st === 'speaking' ? 0.14 : 0.06, 0.2, dt); spin += dt * spinSp;
      ringSp = skEase(ringSp, st === 'thinking' ? 0.8 : st === 'speaking' ? 0.2 : 0.05, 0.2, dt); ringA += dt * ringSp;
      /* heartbeat: two soft beats close together, then a rest (lub-dub). Calm when idle, a little quicker when it
         listens or speaks. Small on purpose: about 2.5% of the radius. */
      const mk = moodK * Math.max(0, 1 - (t - moodAt) / 1200);                 /* the feeling fades over twenty minutes */
      beatHz = skEase(beatHz, (st === 'speaking' ? 1.25 : st === 'thinking' ? 1.45 : st === 'listening' ? 1.05 : 0.85) * (1 + mood[2] * mk), 0.3, dt);
      FU.uCool.value.lerp(new THREE.Vector3(...COOL).lerp(new THREE.Vector3(...mood[0]), mk), 1 - Math.pow(0.3, dt));
      FU.uWarm.value.lerp(new THREE.Vector3(...WARM).lerp(new THREE.Vector3(...mood[1]), mk), 1 - Math.pow(0.3, dt));
      bright = skEase(bright, mood[3] * mk, 0.3, dt);
      breath = Math.sin(t * 1.15) * 0.5 + Math.sin(t * 0.37 + 1.3) * 0.5;                     /* slow, never quite regular */
      nextFlutter -= dt; if (nextFlutter < 0) { nextFlutter = 6 + rng() * 9; flutter = 1; }       /* a shiver now and then */
      flutter *= Math.pow(0.08, dt);
      lookX = skEase(lookX, Math.sin(t * 0.23) * 0.07 + Math.sin(t * 0.61 + 2.0) * 0.03, 0.5, dt);
      lookY = skEase(lookY, Math.sin(t * 0.17 + 0.7) * 0.16 + Math.sin(t * 0.43) * 0.05, 0.5, dt);
      beatT = (beatT + dt * beatHz) % 1;
      { const b1 = Math.exp(-Math.pow((beatT - 0.08) / 0.045, 2)), b2 = Math.exp(-Math.pow((beatT - 0.30) / 0.06, 2)) * 0.6;
        beat = skEase(beat, b1 + b2, 0.00002, dt); }
      ctl.step(dt); grp.scale.setScalar(ctl.zoom * 1.3 * (window.JV_ORB ? 0.55 + 0.45 * fade * fade * (3 - 2 * fade) : 1)); FU.uZoomP.value = Math.sqrt(ctl.zoom);
      tilt.rotation.set(0.18 + ctl.pitch + lookX, ctl.yaw + lookY, 0, 'XYZ'); grp.position.y = breath * 0.012;
      ring.rotation.set(1.22 + ctl.pitch, ctl.yaw * 0.5, 0.12, 'XYZ'); ring.children[0].rotation.y = ringA;
      dust.rotation.set(1.05 + ctl.pitch, t * 0.01, -0.2, 'XYZ'); arcs.rotation.set(ctl.pitch, ctl.yaw * 0.5, 0, 'XYZ'); hud.rotation.set(1.22 + ctl.pitch, ctl.yaw * 0.5, 0.12, 'XYZ');
      const gs = 1.15 + vibS * 0.9 + micS * 0.25 + 0.05 * Math.sin(t * 0.8) + beat * 0.16; glow.scale.set(gs, gs, 1);
      glow.material.opacity = (window.JV_ORB ? 1.7 : 1) * (0.20 + vibS * 0.38 + micS * 0.15 + think * 0.1 + beat * 0.10 + bright * 0.5 + breath * 0.02) * fade * U.uGain.value;
      FU.uTime.value = t; FU.uFade.value = fade * U.uGain.value * (1 + bright * 0.5); FU.uVib.value = Math.min(1, vibS + flutter * 0.10); FU.uMic.value = micS; FU.uThink.value = think;
      FU.uSpin.value = spin; FU.uBeat.value = beat; FU.uAmp.value = amp; FU.uR.value = rad * (1 + beat * 0.026 + breath * 0.012);
      grp.visible = U.uGain.value > 0.02;
      skQuiet(0.93);
    },
    dispose() { ctl.dispose(); scene.remove(grp); grp.traverse(o => { if (o.geometry) o.geometry.dispose(); if (o.material) o.material.dispose(); }); glowT.dispose(); }
  };
};
/* core:voice>> */
