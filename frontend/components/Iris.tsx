'use client';
import {useEffect,useRef} from 'react';
import type {MutableRefObject} from 'react';

export type IrisMode='idle'|'listening'|'thinking'|'speaking';
export const IRIS_COLOR:Record<IrisMode,string>={idle:'167,139,250',listening:'96,170,255',thinking:'244,114,182',speaking:'167,139,250'};

/**
 * Voice iris: a ring of fine radial filaments that stretch with the live voice level, a soft glowing pupil,
 * and two counter-rotating orbit arcs. Each state has its own colour and motion:
 * idle breathes slowly, listening follows the mic, thinking sends a bright sweep round the ring, speaking follows JARVIS's voice.
 */
export default function Iris({mode,levelRef}:{mode:IrisMode;levelRef:MutableRefObject<number>}){
  const ref=useRef<HTMLCanvasElement>(null);const m=useRef(mode);m.current=mode;
  useEffect(()=>{
    const c=ref.current!;const ctx=c.getContext('2d')!;let raf=0,lvl=0,sweep=0;
    const N=120;const amp=new Float32Array(N);let rgb=IRIS_COLOR.idle.split(',').map(Number);
    const fit=()=>{const r=c.getBoundingClientRect(),d=window.devicePixelRatio||1;c.width=r.width*d;c.height=r.height*d;ctx.setTransform(d,0,0,d,0,0)};
    fit();const ro=new ResizeObserver(fit);ro.observe(c);
    const draw=(t:number)=>{
      const w=c.clientWidth,h=c.clientHeight,cx=w/2,cy=h/2,R=Math.min(w,h)*0.33;
      const mode=m.current;const target=IRIS_COLOR[mode].split(',').map(Number);
      rgb=rgb.map((v,i)=>v+(target[i]-v)*0.08);const col=rgb.map(Math.round).join(',');
      const live=mode==='listening'||mode==='speaking'?levelRef.current:0;
      lvl+=(live-lvl)*0.2;const s=t/1000;
      sweep+=mode==='thinking'?0.06:0.008;
      ctx.clearRect(0,0,w,h);ctx.lineCap='round';

      // halo
      const halo=ctx.createRadialGradient(cx,cy,R*0.2,cx,cy,R*1.7);
      halo.addColorStop(0,`rgba(${col},${0.10+lvl*0.18})`);halo.addColorStop(1,'rgba(0,0,0,0)');
      ctx.fillStyle=halo;ctx.fillRect(0,0,w,h);

      // filaments
      for(let i=0;i<N;i++){
        const a=i/N*Math.PI*2-Math.PI/2;
        const wave=Math.sin(a*3+s*1.3)*0.5+Math.sin(a*7-s*2.1)*0.3+Math.sin(a*11+s*0.7)*0.2;
        const breathe=mode==='idle'?0.06+0.04*Math.sin(s*1.2):0.05;
        const sweepBoost=mode==='thinking'?Math.max(0,Math.cos(a-sweep))**12*0.5:0;
        const want=breathe+Math.max(0,wave)*lvl*0.9+sweepBoost;
        amp[i]+=(want-amp[i])*0.25;
        const r0=R*0.92,r1=r0+R*(0.04+amp[i]);
        ctx.strokeStyle=`rgba(${col},${0.35+Math.min(0.65,amp[i]*1.8)})`;ctx.lineWidth=1.6;
        ctx.beginPath();ctx.moveTo(cx+Math.cos(a)*r0,cy+Math.sin(a)*r0);ctx.lineTo(cx+Math.cos(a)*r1,cy+Math.sin(a)*r1);ctx.stroke();
      }

      // orbit arcs
      ctx.lineWidth=1.2;
      ctx.strokeStyle=`rgba(${col},0.55)`;ctx.beginPath();ctx.arc(cx,cy,R*0.8,sweep,sweep+Math.PI*0.7);ctx.stroke();
      ctx.strokeStyle=`rgba(${col},0.3)`;ctx.beginPath();ctx.arc(cx,cy,R*0.74,-sweep*0.7+Math.PI,-sweep*0.7+Math.PI*1.45);ctx.stroke();
      ctx.strokeStyle=`rgba(${col},0.12)`;ctx.beginPath();ctx.arc(cx,cy,R*0.86,0,Math.PI*2);ctx.stroke();

      // pupil
      const pr=R*(0.5+lvl*0.08+(mode==='idle'?Math.sin(s*1.2)*0.01:0));
      const g=ctx.createRadialGradient(cx-pr*0.25,cy-pr*0.3,pr*0.05,cx,cy,pr);
      g.addColorStop(0,`rgba(${col},${0.55+lvl*0.3})`);g.addColorStop(0.55,`rgba(${col},0.16)`);g.addColorStop(1,'rgba(10,14,30,0.2)');
      ctx.fillStyle=g;ctx.beginPath();ctx.arc(cx,cy,pr,0,Math.PI*2);ctx.fill();
      ctx.strokeStyle=`rgba(${col},0.5)`;ctx.lineWidth=1;ctx.beginPath();ctx.arc(cx,cy,pr,0,Math.PI*2);ctx.stroke();
      raf=requestAnimationFrame(draw);
    };
    raf=requestAnimationFrame(draw);return()=>{cancelAnimationFrame(raf);ro.disconnect()};
  },[levelRef]);
  return <canvas ref={ref} className="iriscanvas" aria-hidden/>;
}
