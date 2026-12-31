'use client';
/* Holographic HUD pieces around the JARVIS core: turning rings, readouts, a live voice waveform and a start-up sequence. */
import {useEffect,useRef,useState} from 'react';
import type {MutableRefObject,ReactNode} from 'react';

const P=(r:number,deg:number)=>{const a=(deg-90)*Math.PI/180;return [+(Math.cos(a)*r).toFixed(2),+(Math.sin(a)*r).toFixed(2)]};
const arc=(r:number,a0:number,a1:number)=>{const [x0,y0]=P(r,a0),[x1,y1]=P(r,a1);return `M${x0} ${y0}A${r} ${r} 0 ${a1-a0>180?1:0} 1 ${x1} ${y1}`};
const TICKS=Array.from({length:180},(_,i)=>i*2);

/** Rings drawn around the voice core. Speed and colour follow JARVIS's state (set by the parent's class and --c). */
export function HudRings(){
  return <svg className="rings" viewBox="-300 -300 600 600" aria-hidden>
    <defs>
      <radialGradient id="sweepfill" cx="0" cy="0" r="1"><stop offset="0" stopColor="currentColor" stopOpacity=".0"/><stop offset="1" stopColor="currentColor" stopOpacity=".28"/></radialGradient>
    </defs>
    <circle r="296" className="r-hair"/>
    <g className="r-ticks">{TICKS.map(d=>{const big=d%30===0,mid=d%10===0;const [x0,y0]=P(288,d),[x1,y1]=P(big?266:mid?276:282,d);
      return <line key={d} x1={x0} y1={y0} x2={x1} y2={y1} className={big?'big':''}/>})}</g>
    <g className="r-deg">{[0,90,180,270].map(d=>{const [x,y]=P(252,d);return <text key={d} x={x} y={y}>{String(d).padStart(3,'0')}</text>})}</g>
    <g className="r-seg"><circle r="238" pathLength={360} strokeDasharray="46 6 10 6 2 6 70 6 10 6 46 6 30 6 2 6 70 6 26 6"/></g>
    <g className="r-arcs">{[0,120,240].map(a=><path key={a} d={arc(222,a,a+56)}/>)}</g>
    <g className="r-arcs2">{[30,210].map(a=><path key={a} d={arc(208,a,a+24)}/>)}</g>
    <circle r="200" className="r-dots" pathLength={360} strokeDasharray="0.6 3.4"/>
    <g className="r-sweep"><path d={`M0 0L${P(234,0).join(' ')}${arc(234,0,40).replace(/^M[^A]+/,'')}Z`} fill="url(#sweepfill)"/></g>
    {[45,135,225,315].map(d=>{const [x,y]=P(296,d);return <rect key={d} x={x-3} y={y-3} width="6" height="6" className="r-node" transform={`rotate(45 ${x} ${y})`}/>})}
  </svg>;
}

/** A readout pinned to a corner of the core, with a leader line pointing at it. */
export function Readout({pos,label,value,sub,onClick}:{pos:'tl'|'tr'|'bl'|'br';label:string;value:ReactNode;sub:string;onClick?:()=>void}){
  return <button className={`readout ${pos}`} onClick={onClick}>
    <i className="lead"/><small>{label}</small><b>{value}</b><em>{sub}</em></button>;
}

/** Live voice waveform from the mic / speaker level (0..1); idles as a faint line. */
export function Wave({levelRef,active}:{levelRef:MutableRefObject<number>;active:boolean}){
  const ref=useRef<HTMLCanvasElement>(null);const on=useRef(active);on.current=active;
  useEffect(()=>{const c=ref.current!;const ctx=c.getContext('2d')!;let raf=0,lvl=0;const N=64;const h=new Float32Array(N);
    const draw=(t:number)=>{const d=window.devicePixelRatio||1,w=c.clientWidth,H=c.clientHeight;
      if(c.width!==w*d){c.width=w*d;c.height=H*d}ctx.setTransform(d,0,0,d,0,0);ctx.clearRect(0,0,w,H);
      lvl+=((on.current?levelRef.current:0)-lvl)*0.25;const col=getComputedStyle(c).color;ctx.fillStyle=col;
      const bw=w/N;for(let i=0;i<N;i++){const x=i/(N-1)*2-1;const env=Math.exp(-x*x*2.2);
        const n=Math.abs(Math.sin(i*1.7+t/140)*Math.sin(i*0.6-t/260));const want=0.04+env*(lvl*1.25*n+0.05*n);
        h[i]+=(Math.min(1,want)-h[i])*0.3;const bh=Math.max(1.5,h[i]*H);
        ctx.globalAlpha=0.35+env*0.6;ctx.fillRect(i*bw+bw*0.3,(H-bh)/2,bw*0.4,bh)}
      raf=requestAnimationFrame(draw)};raf=requestAnimationFrame(draw);return()=>cancelAnimationFrame(raf)},[levelRef]);
  return <canvas ref={ref} className="wave" aria-hidden/>;
}

/** 'Rao Asha Kumari' -> 'Asha' (surname first), 'Asha Rao' -> 'Asha'. */
const callName=(n:string)=>{const p=n.trim().split(/\s+/);return p.length>=3?p[1]:p[0]};

/** Short power-on sequence, once per browser session. A tap closes it (and, in the app, starts the spoken briefing). */
export function Boot({name,sources,agents,hint}:{name:string;sources:number;agents:string[];hint?:boolean}){
  const [show,setShow]=useState(false);const [n,setN]=useState(0);const [closing,setClosing]=useState(false);
  const close=()=>{setClosing(true);setTimeout(()=>setShow(false),600)};
  useEffect(()=>{try{if(sessionStorage.getItem('jv-booted'))return;sessionStorage.setItem('jv-booted','1')}catch{}setShow(true)},[]);
  const hour=new Date().getHours();const greet=hour<12?'Good morning':hour<17?'Good afternoon':'Good evening';
  const lines=['JARVIS · CAREER SYSTEMS',`Linking job feed ......... ${sources||'all'} sources`,`Waking agents ............ ${agents.slice(0,4).join(' · ')||'team'}`,
    'Security layer ........... armed','Voice channel ............ open',`${greet}${name?`, ${callName(name)}`:''}.`];
  useEffect(()=>{if(!show)return;if(n<lines.length){const t=setTimeout(()=>setN(n+1),n===0?350:260);return()=>clearTimeout(t)}
    const t=setTimeout(close,hint?6000:900);return()=>clearTimeout(t)},[show,n,lines.length]);  // with the hint, wait for their tap a little
  if(!show)return null;
  return <div className={`boot${closing?' out':''}`} onClick={close}>
    <div className="bootcore"><span/><span/><span/></div>
    <ol>{lines.slice(0,n).map((l,i)=><li key={i} className={i===0?'h':i===lines.length-1?'g':''}>{i>0&&i<lines.length-1?'› ':''}{l}</li>)}</ol>
    {hint&&n>=lines.length&&<p className="boothint">Tap anywhere to hear today’s briefing</p>}
  </div>;
}
