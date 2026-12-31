'use client';
import {useCallback,useEffect,useMemo,useRef,useState} from 'react';
import type {ReactNode} from 'react';
import {
  Activity,ArrowRight,Bell,Bot,BriefcaseBusiness,CalendarCheck,Check,CheckCircle2,CircleAlert,CircleHelp,Copy,ExternalLink,FileText,FileUp,
  Github,Keyboard,Loader2,Linkedin,ListChecks,Mail,MailCheck,Mic,Percent,Plus,Radar,RefreshCw,Search,Send,Settings,Sparkles,Target,Trash2,
  UserRound,Volume2,VolumeX,Wand2,X,Zap,ClipboardList,Users,Brain,ShieldCheck,ShieldAlert,OctagonX,Play,Lock,AtSign,MessageCircle,Menu,LayoutGrid,
} from 'lucide-react';
import {API_BASE,api} from '../lib/api';
import {useVoice} from '../lib/voice';
import type {VoiceState} from '../lib/voice';
import Iris,{IRIS_COLOR} from './Iris';
import {Boot,HudRings,Readout,Wave} from './Hud';
import type {IrisMode} from './Iris';

// ---------- types ----------
type JobCard={job_id:number;title:string;company:string;location:string;url:string;posted_at?:string;tracked?:boolean;status?:string};
type Msg={id:number;role:'user'|'jarvis';text:string;voice?:boolean;created_at:string;jobs?:JobCard[];actions?:string[];show?:string|null};
type Source={name:string;kind:string;stored:number;state:string;listings:number|null;checked_at:string|null;error:string};
type Role={role:string;openings:number;selected:boolean};
type Panel='jobs'|'pipeline'|'profile'|'roles'|'resume'|'linkedin'|'portfolio'|'gmail'|'approvals'|'sources'|'history'|'help'|'answers'|'security'|'outreach';
type ApplySession={state:'filling'|'waiting'|'submitting'|'submitted'|'closed'|'failed'|'blocked';filled:number;unsure:string[];note:string;title:string;company:string};
type Profile={name:string;headline:string;years_experience:string;skills:string;target_roles:string;target_locations:string;
  salary_target:string;summary:string;notes:string;suggested_roles:string[];resume_filename:string;updated_at:string};
type Agent={name:string;role:string;state:'working'|'done'|'idle'|'setup';activity:string};
type Intel={stats:any;funnel:{name:string;value:number}[];ats:any;portfolio:any;linkedin:any;gmail:any;github:string;agents:Agent[];boards:{ok:number;total:number;checked_at:string|null}};
type Alert={id:number;tone:'info'|'good'|'warn';title:string;text:string};
type Step={agent:string;text:string;result:string;state:'running'|'done'|'error'};
type Task={id:number;title:string;steps:Step[];done:boolean;elapsed:number};

const STATUSES=['saved','preparing','applied','assessment','interview','rejected','offer','withdrawn'];
const STATE_TEXT:Record<VoiceState,string>={off:'Tap the core to talk',listening:'Listening…',hearing:'Listening…',transcribing:'Got it, one moment…',thinking:'Thinking…',speaking:'Speaking · tap to interrupt'};
const EDIT_FIELDS:[keyof Profile,string,string][]=[
  ['name','Full name','e.g. Priya Sharma'],['headline','Headline','One line about you, e.g. Backend engineer, Python & AWS'],
  ['years_experience','Experience','e.g. 2 years'],['target_locations','Preferred locations','e.g. Hyderabad, Bengaluru, Remote India'],
  ['salary_target','Salary target','e.g. ₹10–14 LPA'],
];
const AGENT_PANEL:Record<string,Panel>={Scout:'jobs',Atlas:'resume',Echo:'gmail',LinkedIn:'linkedin',Forge:'portfolio',Tracker:'pipeline',Oracle:'roles',Sentinel:'approvals'};
const EMPTY_INTEL:Intel={stats:{},funnel:[],ats:{},portfolio:{},linkedin:{},gmail:{},github:'',agents:[],boards:{ok:0,total:0,checked_at:null}};

// ---------- helpers ----------
const ago=(iso?:string|null)=>{if(!iso)return '—';const s=(Date.now()-new Date(iso).getTime())/1000;return s<60?'just now':s<3600?`${Math.floor(s/60)} min ago`:s<86400?`${Math.floor(s/3600)} h ago`:`${Math.floor(s/86400)} d ago`};
const hhmm=(d:string|Date)=>new Date(d).toLocaleTimeString([], {hour:'2-digit',minute:'2-digit'});
const irisMode=(s:VoiceState,busy:boolean):IrisMode=>busy||s==='thinking'||s==='transcribing'?'thinking':s==='listening'||s==='hearing'?'listening':s==='speaking'?'speaking':'idle';
const fileToB64=(f:File)=>new Promise<string>(ok=>{const r=new FileReader();r.onload=()=>ok(String(r.result).split(',')[1]||'');r.readAsDataURL(f)});
const list=(s?:string)=>(s||'').split(',').map(x=>x.trim()).filter(Boolean);
const cleanErr=(e:any)=>String(e?.message||e).replace(/^API \d+: /,'').replace(/^\{"detail":"|"\}$/g,'');
const cap=(s:string)=>s&&s===s.toLowerCase()?s.replace(/\b\w/g,c=>c.toUpperCase()):s;
const has=(o:any)=>o&&Object.keys(o).length>0;

// ---------- small components ----------
function Modal({icon:I,title,intro,onClose,children,foot,wide}:{icon:any;title:string;intro?:ReactNode;onClose:()=>void;children:ReactNode;foot?:ReactNode;wide?:boolean}){
  return <div className="scrim" onClick={onClose}>
    <div className={`sheet ${wide?'wide':''}`} onClick={e=>e.stopPropagation()} role="dialog" aria-label={title}>
      <header><span className="sheeticon"><I size={18}/></span><h2>{title}</h2><button className="iconbtn" onClick={onClose} aria-label="Close"><X size={16}/></button></header>
      {intro&&<p className="intro">{intro}</p>}
      <div className="sheetbody">{children}</div>
      {foot&&<footer>{foot}</footer>}
    </div></div>;
}
const Say=({children}:{children:ReactNode})=><span className="say"><Mic size={11}/> “{children}”</span>;

/** Animated count: eases from the previous value to the new one. */
function Count({value,suffix=''}:{value:number|null|undefined;suffix?:string}){
  const [shown,setShown]=useState(0);const from=useRef(0);
  useEffect(()=>{if(value==null)return;const a=from.current,b=value,t0=performance.now();let raf=0;
    const step=(t:number)=>{const k=Math.min(1,(t-t0)/700),e=1-Math.pow(1-k,3);setShown(Math.round(a+(b-a)*e));if(k<1)raf=requestAnimationFrame(step);else from.current=b};
    raf=requestAnimationFrame(step);return()=>cancelAnimationFrame(raf)},[value]);
  return <>{value==null?'—':`${shown.toLocaleString()}${suffix}`}</>;
}
/** Score ring 0–100; the arc draws in on mount. */
function Ring({score,size=64}:{score?:number;size?:number}){
  const r=size/2-5,c=2*Math.PI*r,ok=typeof score==='number';
  return <svg className="ring" width={size} height={size} viewBox={`0 0 ${size} ${size}`} aria-label={ok?`${score} out of 100`:'not scored'}>
    <circle cx={size/2} cy={size/2} r={r} className="rtrack"/>
    {ok&&<circle cx={size/2} cy={size/2} r={r} className="rarc" style={{strokeDasharray:c,['--off' as any]:c*(1-score!/100),['--len' as any]:c}} transform={`rotate(-90 ${size/2} ${size/2})`}/>}
    <text x="50%" y="50%" dominantBaseline="central" textAnchor="middle" style={{fontSize:size*0.27}}>{ok?score:'—'}</text>
  </svg>;
}
type Bar={name:string;value:number};
/** Horizontal bars, one hue, shared baseline; hover shows the exact figure. */
function Bars({rows,empty,onRow,unit='opening'}:{rows:Bar[];empty:string;onRow?:(r:Bar)=>void;unit?:string}){
  if(!rows.length||rows.every(r=>!r.value))return <p className="muted small">{empty}</p>;
  const max=Math.max(...rows.map(r=>r.value));
  return <ul className="bars">{rows.map(r=><li key={r.name}>
    <button className="barrow" disabled={!onRow} onClick={()=>onRow?.(r)} title={`${r.name}: ${r.value.toLocaleString()} ${unit}${r.value===1?'':'s'}`}>
      <span className="bname">{r.name}</span><span className="btrack"><i style={{width:`${r.value?Math.max(3,r.value/max*100):0}%`}}/></span><b>{r.value.toLocaleString()}</b>
    </button></li>)}</ul>;
}

// ---------- page ----------
export default function Workspace(){
  const [apps,setApps]=useState<any[]>([]);
  const [approvals,setApprovals]=useState<any[]>([]);
  const [audit,setAudit]=useState<any[]>([]);
  const [sources,setSources]=useState<Source[]>([]);
  const [profile,setProfile]=useState<Profile|null>(null);
  const [roles,setRoles]=useState<{roles:Role[];matching:number;has_resume:boolean;locations:{name:string;count:number}[];companies:{name:string;count:number}[]}>({roles:[],matching:0,has_resume:false,locations:[],companies:[]});
  const [intel,setIntel]=useState<Intel>(EMPTY_INTEL);
  const [msgs,setMsgs]=useState<Msg[]>([]);
  const [apiUp,setApiUp]=useState<boolean|null>(null);
  const [busy,setBusy]=useState(false);
  const [panel,setPanel]=useState<Panel|null>(null);
  const [jobsView,setJobsView]=useState<JobCard[]>([]);
  const [jobsFrom,setJobsFrom]=useState<'jarvis'|'profile'|'search'>('profile');
  const [jobQuery,setJobQuery]=useState('');
  const [typing,setTyping]=useState(false);
  const [typed,setTyped]=useState('');
  const [dragging,setDragging]=useState(false);
  const [uploading,setUploading]=useState(false);
  const [reviewFile,setReviewFile]=useState('');
  const [clock,setClock]=useState('');
  const [narrate,setNarrate]=useState(true);
  const [alerts,setAlerts]=useState<Alert[]>([]);
  const [working,setWorking]=useState('');  // the long task running: queue | ats | linkedin | portfolio | gmail | draft
  const fileRef=useRef<HTMLInputElement>(null);
  const lastAudit=useRef<number|null>(null);

  // ---- alerts in the middle of the screen, optionally spoken ----
  const engineRef=useRef<any>(null);
  const narrateRef=useRef(true);narrateRef.current=narrate;
  const narrQ=useRef<Promise<void>>(Promise.resolve());
  const langRef=useRef(typeof localStorage!=='undefined'&&localStorage.getItem('jv-lang')||'en');  // the language the user last spoke
  const say=useCallback((text:string)=>{
    const e=engineRef.current;if(!narrateRef.current||!e||e.muted||!text)return;
    const lang=langRef.current;
    narrQ.current=narrQ.current.then(async()=>{
      if(e.state!=='off')return;
      let line=text;  // JARVIS's own lines follow the user's language too
      if(lang==='te'||lang==='hi'){try{line=(await api<any>('/voice/translate',{method:'POST',body:JSON.stringify({texts:[text],lang})})).texts[0]||text}catch{}}
      await e.announce(line)}).catch(()=>{});
  },[]);
  const alertHold=useRef(new Set<number>());  // alerts under the mouse don't disappear
  const dismissLater=useCallback((id:number,ms:number)=>{const t=()=>alertHold.current.has(id)?setTimeout(t,800):setAlerts(a=>a.filter(x=>x.id!==id));setTimeout(t,ms)},[]);
  const alert=useCallback((title:string,text='',tone:Alert['tone']='info',speak?:string)=>{
    const id=Date.now()+Math.random();setAlerts(a=>[...a.slice(-2),{id,tone,title,text}]);
    dismissLater(id,tone==='warn'?12000:5000);  // problems stay long enough to read
    if(speak!==undefined)say(speak||`${title}. ${text}`);
  },[say,dismissLater]);

  // ---- data ----
  const loadRoles=useCallback(()=>api<any>('/profile/roles').then(setRoles).catch(()=>{}),[]);
  const describe=useCallback((e:any,appList:any[])=>{
    const t=e.event_type,d=e.detail||'';
    if(t==='jobs.discovery'){const n=d.match(/added=(\d+)/)?.[1]??'0';return `Scout checked the job boards · ${n} new`}
    if(t==='approval.requested')return `Draft ready: ${d}`;
    if(t==='approval.decided')return `Draft ${d}`;
    if(t==='profile.updated')return `Profile updated: ${d}`;
    if(t.startsWith('intel.'))return d;
    if(t.startsWith('application.')){const a=appList.find(x=>String(x.id)===String(e.entity_id));const role=a?`${a.title} · ${cap(a.company)}`:d.split(':')[0];
      if(t==='application.created')return `Tracking ${role}`;return `${role}: ${d.includes(': ')?d.split(': ').pop():d}`}
    return d;
  },[]);
  const refresh=useCallback(async(silent=false)=>{
    try{
      const [ap,p,au,so,pr,it]=await Promise.all([api<any[]>('/applications'),api<any[]>('/approvals'),api<any[]>('/audit?limit=30'),api<Source[]>('/sources'),api<Profile>('/profile'),api<Intel>('/intel/summary')]);
      setApps(ap);setApprovals(p);setAudit(au);setSources(so);setProfile(pr);setIntel(it);setApiUp(true);loadRoles();
      const top=au[0]?.id??0;
      if(lastAudit.current!==null&&!silent){
        const fresh=au.filter(e=>e.id>lastAudit.current!&&!['orchestration.completed','agent.step'].includes(e.event_type));
        if(fresh.length>2)alert(`${fresh.length} new updates`,describe(fresh[0],ap),'info',`${fresh.length} new updates from your team.`);
        else [...fresh].reverse().forEach(e=>alert(describe(e,ap),'',e.event_type.includes('status_changed')?'good':'info',describe(e,ap)));
      }
      lastAudit.current=Math.max(lastAudit.current??0,top);
    }catch{setApiUp(false)}
  },[loadRoles,alert,describe]);
  const [sec,setSec]=useState<any>(null);
  const loadSec=useCallback(()=>api<any>('/security').then(setSec).catch(()=>{}),[]);
  useEffect(()=>{loadSec();const t=setInterval(loadSec,8000);return()=>clearInterval(t)},[loadSec]);
  const loadMsgs=useCallback(()=>api<Msg[]>('/messages?limit=80').then(m=>{setMsgs(m);return m}).catch(()=>[] as Msg[]),[]);
  const searchJobs=useCallback(async(q:string)=>{
    const rows=await api<any[]>(q.trim()?`/jobs?limit=60&q=${encodeURIComponent(q)}`:'/jobs/recommended?limit=40').catch(()=>[]);
    setJobsView(rows.map(j=>({job_id:j.id,title:j.title,company:j.company,location:j.location,url:j.url,posted_at:j.posted_at})));setJobsFrom(q.trim()?'search':'profile');
  },[]);

  useEffect(()=>{
    setNarrate(localStorage.getItem('jarvis.narrate')!=='0');
    refresh(true);loadMsgs();const r=setInterval(()=>refresh(),15000);
    const tick=()=>setClock(new Date().toLocaleTimeString([], {hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false}));tick();const c=setInterval(tick,1000);
    if(!localStorage.getItem('jarvis.welcomed')){localStorage.setItem('jarvis.welcomed','1');setPanel('help')}
    const q=new URLSearchParams(location.search).get('gmail');
    if(q){history.replaceState(null,'',location.pathname);setPanel('gmail');
      setTimeout(()=>alert(q==='connected'?'Gmail connected':'Gmail not connected',q==='connected'?'Press Sync now to read your job emails.':'Google didn’t grant access. Try again.',q==='connected'?'good':'warn'),400)}
    return()=>{clearInterval(r);clearInterval(c)};
  },[refresh,loadMsgs]); // eslint-disable-line react-hooks/exhaustive-deps

  // ---- a conversational turn (voice or typed) ----
  const turn=useCallback(async(text:string,{voice,english='',language=''}:{voice:boolean;english?:string;language?:string})=>{
    setBusy(true);
    setMsgs(m=>[...m,{id:-Date.now(),role:'user',text,voice,created_at:new Date().toISOString()}]);
    try{
      const r=await api<any>('/assistant',{method:'POST',body:JSON.stringify({message:text,voice,english,language})});
      if(['en','te','hi'].includes(r.language)){langRef.current=r.language;try{localStorage.setItem('jv-lang',r.language)}catch{}}
      if(r.show==='none')setPanel(null);
      else if(r.show){setPanel(r.show);if(r.show==='jobs'&&r.jobs?.length){setJobsView(r.jobs);setJobsFrom('jarvis')}}
      loadMsgs();refresh(true);loadSec();loadSessions();
      return r.reply as string;
    }catch{
      const msg='I can’t reach my backend right now. Is it running?';
      setMsgs(m=>[...m,{id:-Date.now()-1,role:'jarvis',text:msg,created_at:new Date().toISOString()}]);
      return msg;
    }finally{setBusy(false)}
  },[loadMsgs,refresh,loadSec]);
  const {engine,levelRef}=useVoice(turn);
  engineRef.current=engine;
  const vstate:VoiceState=engine?.state??'off';
  const mode=irisMode(vstate,busy||!!working);
  // ---- live progress: what JARVIS is doing right now ----
  const [task,setTask]=useState<Task|null>(null);
  const [openSteps,setOpenSteps]=useState(false);
  const hot=busy||!!working||vstate==='transcribing'||vstate==='thinking'||(!!task&&!task.done);
  const hotRef=useRef(hot);hotRef.current=hot;
  useEffect(()=>{let stop=false,t:any;
    const poll=async()=>{try{const r=await api<any>('/activity/now');if(!stop)setTask(r&&r.id?r:null)}catch{}
      if(!stop)t=setTimeout(poll,hotRef.current?600:4000)};
    poll();return()=>{stop=true;clearTimeout(t)}},[]);
  useEffect(()=>{if(hot)setOpenSteps(false)},[hot]);
  useEffect(()=>{if(hot)api<any>('/activity/now').then(r=>setTask(r&&r.id?r:null)).catch(()=>{})},[hot]);
  const talk=()=>{if(!engine)return;if(vstate==='speaking'||vstate==='hearing')engine.interrupt();else engine.toggle()};
  const ask=(t:string)=>{if(engine&&!busy)engine.sendText(t)};
  // ---- focus view: just JARVIS and you; everything else lives in the menu ----
  const [view,setView]=useState<'focus'|'dashboard'>('focus');
  const [menu,setMenu]=useState(false);
  useEffect(()=>{try{if(localStorage.getItem('jv-view')==='dashboard')setView('dashboard')}catch{}},[]);
  const switchView=(v:'focus'|'dashboard')=>{setView(v);setMenu(false);try{localStorage.setItem('jv-view',v)}catch{}};
  // ---- today's briefing: fetched when the app opens, spoken on the first tap (browsers block sound before one) ----
  const [brief,setBrief]=useState<{text:string;at:string}|null>(null);
  const briefSpoken=useRef(false);
  const [briefOpen,setBriefOpen]=useState(true);
  const playBrief=useCallback(async(fresh=false)=>{
    const e=engineRef.current;
    let text=brief?.text||'';
    if(fresh||!text){try{const r=await api<any>(`/briefing?lang=${langRef.current}`);text=r.text;setBrief({text,at:new Date().toISOString()})}catch{return}}
    if(e&&!e.muted&&text){briefSpoken.current=true;e.announce(text)}
  },[brief]);
  useEffect(()=>{
    let first=true;try{first=!sessionStorage.getItem('jv-briefed');sessionStorage.setItem('jv-briefed','1')}catch{}
    const ready=api<any>(`/briefing?lang=${langRef.current}`).then(r=>{setBrief({text:r.text,at:new Date().toISOString()});return r.text as string}).catch(()=>'');
    if(!first)return;
    const onTap=async(ev:PointerEvent)=>{removeEventListener('pointerdown',onTap,true);
      if((ev.target as HTMLElement)?.closest?.('.iris,.hudbtn'))return;  // they tapped to talk: don't talk over them
      const t=await ready;const e=engineRef.current;if(t&&e&&!e.muted&&!briefSpoken.current){briefSpoken.current=true;e.announce(t)}};
    addEventListener('pointerdown',onTap,true);return()=>removeEventListener('pointerdown',onTap,true)},[]);
  const threadRef=useRef<HTMLDivElement>(null);
  const typeRef=useRef<HTMLInputElement>(null);
  useEffect(()=>{const t=threadRef.current;if(t)t.scrollTo({top:t.scrollHeight,behavior:'smooth'})},[msgs.length,hot,engine?.caption,view]);

  // ---- resume import: drop anywhere, or choose a file ----
  const importResume=useCallback(async(f?:File|null)=>{
    if(!f||!engine)return;setUploading(true);setPanel('profile');alert('Reading your resume',f.name,'info','Atlas is reading your resume.');
    try{
      const p=await api<Profile>('/profile/resume',{method:'POST',body:JSON.stringify({filename:f.name,data:await fileToB64(f)})});
      setProfile(p);setReviewFile(f.name);loadRoles();refresh(true);
      alert('Resume imported','Check the details and fix anything that’s off.','good','Your resume is in. Please check the details on screen and fix anything that is off.');
    }catch(e:any){alert('Couldn’t import that file',cleanErr(e),'warn')}
    finally{setUploading(false);if(fileRef.current)fileRef.current.value=''}
  },[engine,loadRoles,refresh,alert]);
  useEffect(()=>{
    let depth=0;const hasFile=(e:DragEvent)=>Array.from(e.dataTransfer?.types||[]).includes('Files');
    const enter=(e:DragEvent)=>{if(!hasFile(e))return;e.preventDefault();depth++;setDragging(true)};
    const over=(e:DragEvent)=>{if(hasFile(e))e.preventDefault()};
    const leave=(e:DragEvent)=>{if(!hasFile(e))return;depth=Math.max(0,depth-1);if(!depth)setDragging(false)};
    const drop=(e:DragEvent)=>{if(!hasFile(e))return;e.preventDefault();depth=0;setDragging(false);if(panel!=='linkedin')importResume(e.dataTransfer?.files?.[0])};
    addEventListener('dragenter',enter);addEventListener('dragover',over);addEventListener('dragleave',leave);addEventListener('drop',drop);
    return()=>{removeEventListener('dragenter',enter);removeEventListener('dragover',over);removeEventListener('dragleave',leave);removeEventListener('drop',drop)};
  },[importResume,panel]);
  useEffect(()=>{const k=(e:KeyboardEvent)=>{if(e.key==='Escape')setPanel(null)};addEventListener('keydown',k);return()=>removeEventListener('keydown',k)},[]);

  // ---- profile editing ----
  const [form,setForm]=useState<Profile|null>(null);
  const [newSkill,setNewSkill]=useState('');
  const [saving,setSaving]=useState(false);
  // reset the form when the panel opens or the saved profile changes, not on every background refresh
  useEffect(()=>{if(panel==='profile'&&profile&&!uploading)setForm({...profile})},[panel,profile?.updated_at,uploading]); // eslint-disable-line react-hooks/exhaustive-deps
  const dirty=!!form&&!!profile&&(['name','headline','years_experience','skills','target_locations','salary_target','summary'] as (keyof Profile)[]).some(k=>form[k]!==profile[k]);
  const setField=(k:keyof Profile,v:string)=>setForm(f=>f&&{...f,[k]:v});
  const skills=list(form?.skills);
  const addSkill=()=>{const s=newSkill.trim();if(s&&!skills.some(x=>x.toLowerCase()===s.toLowerCase()))setField('skills',[...skills,s].join(', '));setNewSkill('')};
  const saveProfile=async()=>{
    if(!form)return;setSaving(true);
    try{const p=await api<Profile>('/profile',{method:'PATCH',body:JSON.stringify(form)});setProfile(p);setForm({...p});setReviewFile('');alert('Profile saved','','good');loadRoles();refresh(true)}
    catch(e){alert('Couldn’t save',cleanErr(e),'warn')}finally{setSaving(false)}
  };

  // ---- role choosing ----
  const [picked,setPicked]=useState<string[]>([]);
  const [customRole,setCustomRole]=useState('');
  const [suggesting,setSuggesting]=useState(false);
  const savedPick=roles.roles.filter(r=>r.selected).map(r=>r.role).join('|');
  useEffect(()=>{if(panel==='roles')setPicked(savedPick?savedPick.split('|'):[])},[panel,savedPick]);
  const togglePick=(r:string)=>setPicked(p=>p.includes(r)?p.filter(x=>x!==r):[...p,r]);
  const rolesDirty=panel==='roles'&&[...picked].sort().join('|')!==savedPick.split('|').filter(Boolean).sort().join('|');
  const addCustomRole=()=>{const r=customRole.trim();if(!r)return;if(!picked.includes(r))setPicked(p=>[...p,r]);
    if(!roles.roles.some(x=>x.role.toLowerCase()===r.toLowerCase()))setRoles(s=>({...s,roles:[...s.roles,{role:r,openings:0,selected:false}]}));setCustomRole('')};
  const saveRoles=async(thenFind=false)=>{
    await api('/profile',{method:'PATCH',body:JSON.stringify({target_roles:picked.join(', ')})}).catch(e=>alert('Couldn’t save',cleanErr(e),'warn'));
    await refresh(true);alert(picked.length?`Targeting ${picked.length} role${picked.length>1?'s':''}`:'No target roles selected','','good');
    if(thenFind){await searchJobs('');setPanel('jobs')}
  };
  const suggest=async()=>{setSuggesting(true);try{setRoles(await api('/profile/roles/suggest',{method:'POST'}))}catch(e){alert('Couldn’t suggest roles',cleanErr(e),'warn')}finally{setSuggesting(false)}};

  // ---- the apply queue: JARVIS picks fresh matches and prepares each one ----
  const autoApply=async()=>{
    if(!profile?.target_roles){setPanel('roles');alert('Choose your target roles first','JARVIS applies only to roles you pick.','warn','First, choose the roles you want. Then I can prepare applications.');return}
    setWorking('queue');alert('Finding fresh roles for you','Only open roles from the last few weeks, at your level.','info','Scout is finding fresh roles at your level.');
    try{
      const r=await api<any>('/autopilot',{method:'POST',body:JSON.stringify({limit:10})});
      await refresh(true);
      if(r.queued.length){setPanel('pipeline');
        alert(`${r.queued.length} applications ready`,'Each has a cover note. Press Fill for me and JARVIS fills the form in your browser.','good',
          `Done. I prepared ${r.queued.length} applications with cover notes. Press fill for me, and I'll fill each form in your browser.`)}
      else alert('No new matches right now',r.message,'info',r.message);
    }catch(e){alert('Couldn’t prepare applications',cleanErr(e),'warn')}finally{setWorking('')}
  };

  // ---- intelligence: ATS, LinkedIn, GitHub, Gmail ----
  const [atsJob,setAtsJob]=useState('');
  const [atsResult,setAtsResult]=useState<any>(null);
  const runAts=async()=>{
    setWorking('ats');say('Atlas is scoring your resume.');
    try{const r=await api<any>('/intel/ats',{method:'POST',body:JSON.stringify({job_id:atsJob?Number(atsJob):null})});setAtsResult(r);refresh(true);
      alert(`Resume score ${r.score}/100`,r.suggestions?.[0]||'','good',`Your resume scores ${r.score} out of 100. Top fix: ${r.suggestions?.[0]||''}`)}
    catch(e){alert('Couldn’t score the resume',cleanErr(e),'warn')}finally{setWorking('')}
  };
  const [liText,setLiText]=useState('');
  const liFile=useRef<HTMLInputElement>(null);
  const runLinkedIn=async(f?:File|null)=>{
    setWorking('linkedin');say('Reviewing your LinkedIn profile.');
    try{const body=f?{filename:f.name,data:await fileToB64(f)}:{text:liText};
      const r=await api<any>('/intel/linkedin',{method:'POST',body:JSON.stringify(body)});refresh(true);
      alert(`LinkedIn score ${r.score}/100`,r.suggestions?.[0]||'','good',`Your LinkedIn profile scores ${r.score} out of 100. ${r.suggestions?.[0]||''}`)}
    catch(e){alert('Couldn’t review the profile',cleanErr(e),'warn')}finally{setWorking('');if(liFile.current)liFile.current.value=''}
  };
  const [ghUser,setGhUser]=useState('');
  useEffect(()=>{if(panel==='portfolio')setGhUser(u=>u||intel.portfolio?.username||intel.github||'')},[panel,intel.github,intel.portfolio?.username]);
  const runPortfolio=async()=>{
    setWorking('portfolio');say('Forge is reviewing your GitHub.');
    try{const r=await api<any>('/intel/portfolio',{method:'POST',body:JSON.stringify({username:ghUser})});refresh(true);
      alert(`Portfolio score ${r.score}/100`,`${r.repos} projects · ${r.recent} active lately`,'good',`Your GitHub portfolio scores ${r.score} out of 100. ${r.suggestions?.[0]||''}`)}
    catch(e){alert('Couldn’t review GitHub',cleanErr(e),'warn')}finally{setWorking('')}
  };
  const syncGmail=async()=>{
    setWorking('gmail');say('Echo is reading your job emails.');
    try{const r=await api<any>('/gmail/sync',{method:'POST'});refresh(true);
      const n=Object.values(r.counts||{}).reduce((a:any,b:any)=>a+b,0) as number;
      alert(`Read ${n} job emails`,r.updates.length?`Updated: ${r.updates.join(', ')}`:'No application changes.','good',
        `I read ${n} job emails.${r.updates.length?` I updated ${r.updates.length} application${r.updates.length>1?'s':''}.`:''}`)}
    catch(e){alert('Gmail sync failed',cleanErr(e),'warn')}finally{setWorking('')}
  };
  const disconnectGmail=async()=>{await api('/gmail',{method:'DELETE'});refresh(true);alert('Gmail disconnected','','info')};

  // ---- assisted applying: JARVIS fills the real form in a browser window, the user presses Submit ----
  const [answers,setAnswers]=useState<any>(null);
  const [ansForm,setAnsForm]=useState<Record<string,string>>({});
  const [sessions,setSessions]=useState<Record<string,ApplySession>>({});
  const resumeFileRef=useRef<HTMLInputElement>(null);
  const loadAnswers=useCallback(()=>api<any>('/apply/answers').then(r=>{setAnswers(r);setAnsForm(r.answers);return r}),[]);
  useEffect(()=>{if(panel==='answers'||panel==='pipeline')loadAnswers().catch(()=>{})},[panel,loadAnswers]);
  const saveAnswers=async()=>{setWorking('answers');
    try{const r=await api<any>('/apply/answers',{method:'PUT',body:JSON.stringify({answers:ansForm})});setAnswers(r);
      alert('Application answers saved',r.ready?'JARVIS can now fill application forms.':'Add your email, phone and resume file to start.','good')}
    catch(e){alert('Couldn’t save',cleanErr(e),'warn')}finally{setWorking('')}};
  const attachResume=async(f?:File|null)=>{if(!f)return;setWorking('answers');
    try{const r=await api<any>('/apply/resume-file',{method:'POST',body:JSON.stringify({filename:f.name,data:await fileToB64(f)})});setAnswers(r);alert('Resume file attached',f.name,'good')}
    catch(e){alert('Couldn’t attach that file',cleanErr(e),'warn')}finally{setWorking('');if(resumeFileRef.current)resumeFileRef.current.value=''}};
  const sessRef=useRef(sessions);sessRef.current=sessions;
  const loadSessions=useCallback(()=>api<Record<string,ApplySession>>('/apply/sessions').then(r=>{
    if(Object.keys(r).some(k=>r[k].state==='submitted'&&sessRef.current[k]?.state!=='submitted'))refresh(true);  // its audit event raises the alert
    for(const k of Object.keys(r))if(r[k].state==='blocked'&&sessRef.current[k]&&sessRef.current[k].state!=='blocked'){
      alert(`${cap(r[k].company)} didn’t take the application`,`${r[k].note}. Press Apply in my browser on its card.`,'warn',
        `${cap(r[k].company)} refused the submission. Its site checks for automated browsers. Press Apply in my browser on the card, and I'll give you every answer to paste.`);refresh(true)}
    setSessions(r)}).catch(()=>{}),[refresh]);
  useEffect(()=>{loadSessions()},[loadSessions]);
  const liveForms=Object.values(sessions).some(x=>['filling','waiting','submitting'].includes(x.state));
  // stuck applications: talk it through with JARVIS, or apply in your own browser with the answers ready
  const [sheetFor,setSheetFor]=useState<number|null>(null);
  const [sheet,setSheet]=useState<any>(null);
  const applyMyself=async(id:number)=>{if(sheetFor===id){setSheetFor(null);return}setSheetFor(id);setSheet(null);setContactsFor(null);
    try{setSheet(await api<any>(`/apply/${id}/sheet`))}catch(e){alert('Couldn’t load your answers',cleanErr(e),'warn')}};
  const tellJarvis=(a:any)=>{const st=sessions[a.id];setPanel(null);setTyping(true);
    setTyped(`My ${a.title} application at ${cap(a.company)} isn't going through${st?.note?` (${st.note})`:''}. `);
    if(view==='focus')setTimeout(()=>{const i=typeRef.current;if(i){i.focus();i.setSelectionRange(i.value.length,i.value.length)}},80);
    say('Tell me what you see, and I will help you get it through.')};
  useEffect(()=>{if(!liveForms&&panel!=='pipeline')return;const t=setInterval(loadSessions,3000);return()=>clearInterval(t)},[liveForms,panel,loadSessions]);
  // answers JARVIS learned from forms you submitted
  const [memory,setMemory]=useState<{key:string;label:string;value:string;from?:string}[]>([]);
  const loadMemory=useCallback(()=>api<any[]>('/apply/memory').then(setMemory).catch(()=>{}),[]);
  useEffect(()=>{if(panel==='answers')loadMemory()},[panel,loadMemory]);
  const editMemory=async(key:string,value:string)=>{try{setMemory(await api<any[]>(`/apply/memory/${encodeURIComponent(key)}`,{method:'PATCH',body:JSON.stringify({value})}));alert('Answer updated','','good')}catch(e){alert('Couldn’t save',cleanErr(e),'warn')}};
  const forget=async(key:string)=>{setMemory(await api<any[]>(`/apply/memory/${encodeURIComponent(key)}`,{method:'DELETE'}))};
  // recruiters for a role, and the outreach drafts
  const [contactsFor,setContactsFor]=useState<number|null>(null);
  const [contacts,setContacts]=useState<any>(null);
  const [newContact,setNewContact]=useState({name:'',title:'',linkedin:'',email:''});
  const showContacts=async(id:number)=>{if(contactsFor===id){setContactsFor(null);return}setContactsFor(id);setSheetFor(null);setContacts(null);
    try{setContacts(await api<any>(`/apply/${id}/contacts`))}catch(e){alert('Couldn’t load contacts',cleanErr(e),'warn')}};
  const saveContact=async()=>{if(!contacts)return;
    try{const people=await api<any[]>('/apply/contacts',{method:'POST',body:JSON.stringify({company:contacts.company,...newContact})});
      setContacts((c:any)=>({...c,people}));setNewContact({name:'',title:'',linkedin:'',email:''});alert('Recruiter saved',`JARVIS will address ${contacts.company} messages to them.`,'good')}
    catch(e){alert('Couldn’t save',cleanErr(e),'warn')}};
  const writeOutreach=async(id:number)=>{setWorking('outreach');say('Writing a LinkedIn note and an email for this role.');
    try{const r=await api<any>(`/apply/${id}/outreach`,{method:'POST'});await refresh(true);
      alert(r.drafts?`${r.drafts} messages written`:'Already written',r.drafts?'Review them in Messages, then send.':'They’re waiting in Messages.','good',r.drafts?'Your LinkedIn note and email are ready in Messages.':undefined)}
    catch(e){alert('Couldn’t write messages',cleanErr(e),'warn')}finally{setWorking('')}};
  // everyone to contact, across all companies being applied to
  const [reach,setReach]=useState<any>(null);
  const [addFor,setAddFor]=useState<string|null>(null);
  const loadReach=useCallback(()=>api<any>('/outreach').then(setReach).catch(e=>alert('Couldn’t load contacts',cleanErr(e),'warn')),[]);
  useEffect(()=>{if(panel==='outreach'){setReach(null);loadReach()}},[panel,loadReach]);
  const savePerson=async(company:string)=>{
    try{await api<any[]>('/apply/contacts',{method:'POST',body:JSON.stringify({company,...newContact})});
      setNewContact({name:'',title:'',linkedin:'',email:''});setAddFor(null);await loadReach();alert('Saved',`JARVIS will address ${cap(company)} messages to them.`,'good')}
    catch(e){alert('Couldn’t save',cleanErr(e),'warn')}};
  const copyText=(t:string,what:string)=>{navigator.clipboard.writeText(t);alert(`${what} copied`,'','good')};
  // ---- security: the user owns every permission and approves each outside action ----
  const setPerm=async(key:string,on:boolean)=>{try{setSec(await api<any>('/security/permissions',{method:'PUT',body:JSON.stringify({[key]:on})}));
    alert(on?'Permission allowed':'Permission turned off','','info')}catch(e){alert('Couldn’t change it',cleanErr(e),'warn')}};
  const stopAgent=async()=>{setSec(await api<any>('/security/stop',{method:'POST'}));setWorking('');
    alert('JARVIS is stopped','Nothing runs except reading until you resume.','warn','Stopped. I will not do anything until you resume me.')};
  const resumeAgent=async()=>{setSec(await api<any>('/security/resume',{method:'POST'}));alert('JARVIS resumed','','good','Resumed.')};
  const decideAction=async(id:number,ok:boolean)=>{setWorking(`act${id}`);
    try{const r=await api<any>(`/security/actions/${id}/${ok?'approve':'reject'}`,{method:'POST'});await Promise.all([loadSec(),refresh(true),loadSessions()]);
      if(!ok)alert('Declined','Nothing was done.','info');
      else if(r.sent)alert('Email sent',`To ${r.to}`,'good',`Sent to ${r.to}.`);
      else if(r.results)alert('Filling the forms','Check the pink fields in the browser, then press Submit.','good',r.message)
      else if(r.started)alert('Filling the forms',r.note,'good')
      else if('submitted' in r)alert(r.submitted?'Application submitted':'Not submitted yet',r.note,r.submitted?'good':'warn',r.note)
      else if('clicked' in r)alert(r.clicked?'Clicked':'Couldn’t click that',r.note||'','info')}
    catch(e){alert('Couldn’t do it',cleanErr(e),'warn')}finally{setWorking('');loadSec()}};
  const [sendAsk,setSendAsk]=useState<{draft:number;approval:number;to:string;subject:string}|null>(null);
  const requestSend=async(draftId:number)=>{
    try{const r=await api<any>(`/drafts/${draftId}/send-request`,{method:'POST',body:JSON.stringify({})});setSendAsk({draft:draftId,approval:r.approval_id,to:r.to,subject:r.subject});loadSec()}
    catch(e){alert('Can’t send this yet',cleanErr(e),'warn')}};
  const toGmailDrafts=async(draftId:number)=>{try{await api(`/drafts/${draftId}/gmail-draft`,{method:'POST'});alert('Saved in your Gmail drafts','Nothing was sent.','good')}
    catch(e){alert('Couldn’t save to Gmail',cleanErr(e),'warn')}};
  const fillApps=async(ids:number[],count=1)=>{
    const a=answers||await loadAnswers().catch(()=>null);
    if(!a?.ready){setPanel('answers');alert('One-time setup first','Add your email, phone and resume file, and JARVIS reuses them on every form.','warn',
      'First, add your contact details and resume file once. Then I can fill the forms for you.');return}
    setWorking('fill');say(ids.length===1||count===1?'Opening the application in your browser. I will fill it and stop at submit.':`Filling ${count} applications in your browser.`);
    try{const r=await api<any>('/apply/fill',{method:'POST',body:JSON.stringify({application_ids:ids})});loadSessions();
      const ok=r.results.filter((x:any)=>x.state==='waiting'||x.state==='submitting');
      const need=ok.reduce((n:number,x:any)=>n+x.unsure.length,0);
      const drafts=ok.reduce((n:number,x:any)=>n+(x.drafts||0),0),remembered=ok.reduce((n:number,x:any)=>n+(x.remembered||0),0);
      if(drafts||remembered)setTimeout(()=>alert(drafts?`${drafts} outreach messages written`:'Used your earlier answers',
        [remembered?`${remembered} answer${remembered>1?'s':''} reused from earlier forms.`:'',drafts?'LinkedIn notes and emails are in Messages.':''].filter(Boolean).join(' '),'info'),1500);
      if(ok.length)alert(`${ok.length} form${ok.length>1?'s':''} filled in your browser`,need?`${need} field${need>1?'s':''} marked pink need you. Then press Submit.`:'Check it, then press Submit.','good',
        need?`Filled. ${need} field${need>1?'s':''} need your answer, marked in pink. Then press submit, and I'll mark it applied.`:'All filled. Check it and press submit. I will mark it applied.');
      else alert('Couldn’t fill the form',r.results.length?'The reason is on its card. Use Apply in my browser there.':r.message,'warn',r.results.length?'I couldn’t fill that form. Use Apply in my browser on its card.':r.message);
    }catch(e){const m=cleanErr(e);if(/Application answers/.test(m))setPanel('answers');alert('Couldn’t fill the form',m,'warn')}finally{setWorking('')}
  };

  // ---- other actions ----
  const track=async(id:number)=>{await api(`/jobs/${id}/application`,{method:'POST'}).catch(()=>{});setJobsView(v=>v.map(j=>j.job_id===id?{...j,tracked:true}:j));refresh(true)};
  const updateApp=async(id:number,status:string)=>{await api(`/applications/${id}`,{method:'PATCH',body:JSON.stringify({status})}).catch(()=>{});refresh(true);
    if(status==='applied')alert('Marked as applied','Tracker will watch for replies.','good','Marked as applied. Nice work.')};
  const decide=async(id:number,decision:string)=>{await api(`/approvals/${id}/decision`,{method:'POST',body:JSON.stringify({decision})}).catch(()=>{});refresh(true)};
  const [checking,setChecking]=useState(false);
  const checkSources=async()=>{setChecking(true);try{const r=await api<any>('/jobs/discover',{method:'POST'});await refresh(true);alert('Job boards checked',`${r.added} new · ${r.closed??0} closed`,'good')}finally{setChecking(false)}};
  const clearHistory=async()=>{await api('/messages',{method:'DELETE'});loadMsgs()};
  const open=(p:Panel)=>{setPanel(p);if(p==='jobs'&&!jobsView.length)searchJobs('')};
  const [vprefs,setVprefs]=useState({language:'auto',reply:'same'});
  useEffect(()=>{api<any>('/voice/prefs').then(p=>{setVprefs(p);engineRef.current?.setLang(p.language)}).catch(()=>{})},[]);
  const saveVprefs=async(change:Partial<typeof vprefs>)=>{const p=await api<any>('/voice/prefs',{method:'PUT',body:JSON.stringify({...vprefs,...change})});
    setVprefs(p);engine?.setLang(p.language);alert('Language saved','','good')};
  const setNarration=(on:boolean)=>{setNarrate(on);localStorage.setItem('jarvis.narrate',on?'1':'0')};

  // ---- messages JARVIS writes ----
  const [compose,setCompose]=useState({kind:'email' as 'email'|'linkedin',job_id:'',recipient:'',notes:''});
  const writeAbout=(id:number)=>{setCompose(c=>({...c,job_id:String(id)}));setPanel('approvals')};
  const writeDraft=async()=>{
    setWorking('draft');
    try{await api('/drafts',{method:'POST',body:JSON.stringify({kind:compose.kind,job_id:compose.job_id?Number(compose.job_id):null,recipient:compose.recipient,notes:compose.notes})});
      setCompose(c=>({...c,notes:''}));await refresh(true);alert('Draft ready','Review it below, then copy and send.','good','Your draft is ready to review.')}
    catch(e){alert('Couldn’t write the message',cleanErr(e),'warn')}finally{setWorking('')}
  };

  // ---- derived ----
  const pending=approvals.filter(a=>a.status==='pending'&&a.action_type!=='action');
  const lastJarvis=[...msgs].reverse().find(m=>m.role==='jarvis');
  const lastUser=[...msgs].reverse().find(m=>m.role==='user');
  const tracked=new Set(apps.map(a=>a.job_id));
  const targets=list(profile?.target_roles);
  // the same role posted for several cities shows once
  const sameRole=useMemo(()=>{const m=new Map<string,any[]>();
    apps.filter(a=>a.status==='preparing').forEach(a=>{const k=`${(a.company||'').toLowerCase()}|${(a.title||'').toLowerCase().replace(/\W+/g,' ').trim()}`;m.set(k,[...(m.get(k)||[]),a])});
    return m},[apps]);
  const queue=useMemo(()=>[...sameRole.values()].map(g=>g[0]),[sameRole]);
  const alsoPosted=(a:any)=>{for(const g of sameRole.values())if(g[0].id===a.id)return g.slice(1);return []};
  const others=apps.filter(a=>a.status!=='preparing');
  const S=intel.stats||{};
  const activeAgents=intel.agents.filter(a=>a.state==='working'||a.state==='done').length;
  const jobChoices=useMemo(()=>{const seen=new Map<number,{id:number;title:string;company:string}>();
    apps.forEach(a=>seen.set(a.job_id,{id:a.job_id,title:a.title,company:a.company}));
    jobsView.forEach(j=>seen.has(j.job_id)||seen.set(j.job_id,{id:j.job_id,title:j.title,company:j.company}));
    return [...seen.values()].slice(0,40)},[apps,jobsView]);
  const log=useMemo(()=>audit.filter(e=>!['orchestration.completed','agent.step'].includes(e.event_type)).slice(0,5).map(e=>({id:e.id,t:e.created_at,text:describe(e,apps)})),[audit,apps,describe]);
  const g=intel.gmail||{};

  // ---------- render ----------
  const caption=vstate==='listening'||vstate==='hearing'?(engine?.caption||''):'';
  const tiles:[any,string,ReactNode,string,()=>void][]=[
    [Radar,'Matches',<Count value={S.fresh}/>,S.new_week?`+${S.new_week} this week`:'fresh roles',()=>{searchJobs('');setPanel('jobs')}],
    [Zap,'To apply',<Count value={S.queue}/>,'prepared',()=>open('pipeline')],
    [Send,'Applied',<Count value={S.applied}/>,'sent',()=>open('pipeline')],
    [CalendarCheck,'Interviews',<Count value={S.interviews}/>,S.offers?`${S.offers} offer${S.offers>1?'s':''}`:'and tests',()=>open('pipeline')],
    [Percent,'Replies',S.response_rate==null?'—':<Count value={S.response_rate} suffix="%"/>,'reply rate',()=>open('pipeline')],
    [MailCheck,'Drafts',<Count value={S.pending}/>,'to approve',()=>open('approvals')],
  ];
  const intelCards:[any,string,Panel,number|undefined,string,string][]=[
    [FileText,'Resume ATS','resume',intel.ats?.score,has(intel.ats)?`${intel.ats.missing?.length??0} keywords missing`:profile?.resume_filename?'Not scored yet':'Upload your resume',has(intel.ats)?'Rescore':'Score now'],
    [Linkedin,'LinkedIn','linkedin',intel.linkedin?.score,has(intel.linkedin)?`${(intel.linkedin.checks||[]).filter((c:any)=>c.status!=='good').length} things to improve`:'Not reviewed yet','Review'],
    [Github,'Portfolio','portfolio',intel.portfolio?.score,has(intel.portfolio)?`${intel.portfolio.repos} projects · ${intel.portfolio.stars} ★`:intel.github?`@${intel.github}`:'Add GitHub username','Analyse'],
    [Mail,'Gmail','gmail',undefined,g.connected?(g.last_sync?`${g.counts?.interview||0} interviews · ${g.counts?.assessment||0} tests`:'Connected · not synced'):'Not connected',g.connected?'Sync':'Connect'],
  ];

  const left=<aside className="col">
    <section className="card agents">
      <header className="ch"><h3><Bot size={15}/> Agent team</h3><span className="pill">{activeAgents}/{intel.agents.length||8} active</span></header>
      <ul>{intel.agents.map(a=><li key={a.name}><button className="agent" onClick={()=>open(AGENT_PANEL[a.name])}>
        <span className={`av ${a.state}`}>{a.name[0]}</span>
        <span className="atext"><b>{a.name} <em>{a.role}</em></b><small>{a.activity}</small></span>
        <i className={`sdot ${a.state}`} title={a.state==='setup'?'Needs setup':a.state}/></button></li>)}</ul>
    </section>
    <section className="card targets">
      <header className="ch"><h3><Target size={15}/> Targeting</h3><button className="link" onClick={()=>open('roles')}>Change <ArrowRight size={12}/></button></header>
      <div className="chips">{targets.length?targets.slice(0,3).map(t=><span key={t} className="chip on">{cap(t)}</span>):<span className="muted small">No roles chosen yet</span>}{targets.length>3&&<span className="chip">+{targets.length-3} more</span>}</div>
    </section>
  </aside>;

  const center=<section className="center" style={{['--c' as any]:IRIS_COLOR[mode]}}>
    <div className="hero">
      <div><h1>Career Command Centre</h1><p>Your AI team finds fresh roles, prepares applications and follows up.</p></div>
      <div className="herobtns">
        <button className="btn primary big" onClick={autoApply} disabled={working==='queue'}><Zap size={15} className={working==='queue'?'spin':''}/> {working==='queue'?'Preparing…':'Auto-apply'}</button>
        <button className={`btn big ${engine?.active?'live':''}`} onClick={()=>engine?.active?engine.stop():talk()} title={engine?.active?'End the conversation':'Start talking'}><Mic size={15}/> {engine?.active?'In conversation · end':'Talk to JARVIS'}</button>
      </div>
    </div>
    <div className="tiles">{tiles.map(([I,label,val,sub,go])=><button key={label} className="tile" onClick={go}>
      <span className="ti"><I size={15}/></span><small>{label}</small><b>{val}</b><em>{sub}</em></button>)}</div>
    <div className="core">
      <button className="iris" onClick={talk} aria-label="Talk to JARVIS"><Iris mode={mode} levelRef={levelRef}/>
        <span className="irislabel"><b>JARVIS</b><small>{working?'working':mode==='idle'?'ready':mode}</small></span></button>
      <div className="corecopy">
        <p className="state">{working?'Working on it…':busy&&vstate==='off'?'Thinking…':engine?.paused&&vstate==='off'?'Paused · tap the core or say “Jarvis”':STATE_TEXT[vstate]}</p>
        {(()=>{
          const listening=vstate==='listening'||vstate==='hearing';
          const heardNow=listening?engine?.caption:vstate==='transcribing'?(engine?.caption||'…'):(engine?.heard||lastUser?.text||'');
          const steps:Step[]=vstate==='transcribing'?[{agent:'JARVIS',text:'Turning your voice into text',result:'',state:'running'}]:hot&&task?.done?[]:(task?.steps||[]);
          const showSteps=steps.length>0&&(hot||(task&&task.elapsed<600));
          return <div className="convo">
            {heardNow&&<div className={`heard ${listening?'live':''}`}><small>{listening?'Hearing':'You said'}</small><p>{heardNow}</p></div>}
            {showSteps&&!hot&&<button className="stepsum" onClick={()=>setOpenSteps(o=>!o)}><Check size={13}/> Done in {task?.elapsed}s · {steps.length} step{steps.length>1?'s':''} by {[...new Set(steps.map(x=>x.agent))].join(', ')} <em>{openSteps?'hide':'show'}</em></button>}
            {showSteps&&(hot||openSteps)&&<ol className="steps">{steps.slice(-6).map((st,i)=><li key={i} className={st.state}>
              <span className="sicon">{st.state==='running'?<Loader2 size={13} className="spin"/>:st.state==='error'?<CircleAlert size={13}/>:<Check size={13}/>}</span>
              <b>{st.agent}</b><span className="stext">{st.text}</span>{st.result&&<em>{st.result}</em>}</li>)}</ol>}
            {!hot&&lastJarvis&&!listening&&<div className="reply"><small>JARVIS</small><p>{lastJarvis.text}</p></div>}
            {!hot&&listening&&lastJarvis&&!heardNow&&<div className="reply dim"><small>JARVIS</small><p>{lastJarvis.text}</p></div>}
            {!lastJarvis&&!heardNow&&!showSteps&&<p className="hint">Tap the core and talk like you would to a person: “apply to fresh AI engineer roles”, “score my resume”, “what’s new this week?” I’ll keep listening after each answer.</p>}
          </div>})()}
        <div className="controls">
          {engine?.active&&<button className="ctl" onClick={()=>engine.stop()}><X size={14}/> End</button>}
          <button className={`ctl ${engine?.muted?'on':''}`} onClick={()=>engine?.setMuted(!engine.muted)}>{engine?.muted?<VolumeX size={14}/>:<Volume2 size={14}/>} {engine?.muted?'Muted':'Voice on'}</button>
          <button className={`ctl ${typing?'on':''}`} onClick={()=>setTyping(t=>!t)}><Keyboard size={14}/> Type</button>
        </div>
        {typing&&<form className="typebox" onSubmit={e=>{e.preventDefault();const t=typed.trim();if(t){setTyped('');ask(t)}}}>
          <input autoFocus value={typed} onChange={e=>setTyped(e.target.value)} placeholder="Type a request and press Enter" disabled={busy}/></form>}
        {engine?.error&&<p className="err">{engine.error}</p>}
      </div>
    </div>
    <section className="card log">
      <header className="ch"><h3><Activity size={15}/> Live activity</h3><span className="live"><i/> live</span></header>
      <ol>{log.length?log.map(l=><li key={l.id}><time>{hhmm(l.t)}</time><span>{l.text}</span></li>):<li className="muted">Your team’s actions will appear here.</li>}</ol>
    </section>
  </section>;

  const listeningNow=vstate==='listening'||vstate==='hearing';
  const liveSteps:Step[]=vstate==='transcribing'?[{agent:'JARVIS',text:'Turning your voice into text',result:'',state:'running'}]:(hot&&task&&!task.done?task.steps:[]);
  const speakingNow=vstate==='speaking';
  const LANG_NAME:Record<string,string>={en:'ENGLISH',te:'తెలుగు',hi:'हिंदी'};
  const today=clock?new Date().toLocaleDateString('en-IN',{weekday:'short',day:'2-digit',month:'short',year:'numeric'}).toUpperCase():'';
  const focus=<section className={`focus hud m-${mode}`} style={{['--c' as any]:IRIS_COLOR[mode]}}>
    <aside className="hrail">
      <div className="hpanel"><header><span>System</span><i className="pulse"/> {apiUp===false?'offline':'online'}</header>
        <div className="bigclock">{clock||'--:--:--'}</div><small className="hdate">{today}</small>
        <ul className="sysl">
          <li><span>Job feed</span><b className={intel.boards.total&&intel.boards.ok<intel.boards.total?'warn':''}>{intel.boards.ok}/{intel.boards.total||'—'}</b></li>
          <li><span>Agents</span><b>{activeAgents}/{intel.agents.length||8}</b></li>
          <li><span>Security</span><b className={sec?.paused?'bad':''}>{sec?.paused?'stopped':'armed'}</b></li>
          <li><span>Language</span><b>{LANG_NAME[langRef.current]||'AUTO'}</b></li>
        </ul></div>
      <div className="hpanel"><header><span>Agents</span>{activeAgents} active</header>
        <div className="arows">{intel.agents.map(a=><button key={a.name} className={`arow ${a.state}`} onClick={()=>open(AGENT_PANEL[a.name])} title={a.activity}>
          <span>{a.name}</span><i><u/></i><em>{a.state==='setup'?'setup':a.state}</em></button>)}</div></div>
      <div className="hpanel grow"><header><span>Activity</span><i className="pulse"/> live</header>
        <ol className="hlog">{log.length?log.map(l=><li key={l.id}><time>{hhmm(l.t)}</time><span>{l.text}</span></li>):<li className="muted">Waiting for the first action.</li>}</ol></div>
    </aside>
    <div className="hcore">
      <div className="reactor">
        <HudRings/>
        <button className="iris fiiris" onClick={talk} aria-label="Talk to JARVIS"><Iris mode={mode} levelRef={levelRef}/>
          <span className="irislabel"><b>JARVIS</b><small>{working?'working':mode==='idle'?'online':mode}</small></span></button>
        <Readout pos="tl" label="Matches" value={<Count value={S.fresh}/>} sub={S.new_week?`+${S.new_week} this week`:'fresh roles'} onClick={()=>{searchJobs('');setPanel('jobs')}}/>
        <Readout pos="tr" label="Ready to apply" value={queue.length} sub="prepared" onClick={()=>open('pipeline')}/>
        <Readout pos="bl" label="Applied" value={<Count value={S.applied}/>} sub={S.response_rate==null?'awaiting replies':`${S.response_rate}% replied`} onClick={()=>open('pipeline')}/>
        <Readout pos="br" label="Interviews" value={<Count value={S.interviews}/>} sub={S.offers?`${S.offers} offer${S.offers>1?'s':''}`:'and tests'} onClick={()=>open('pipeline')}/>
      </div>
      <p className="state">{working?'Working on it…':busy&&vstate==='off'?'Thinking…':engine?.paused&&vstate==='off'?'Paused · tap the core or say “Jarvis”':STATE_TEXT[vstate]}</p>
      <Wave levelRef={levelRef} active={listeningNow||speakingNow}/>
      <div className="controls fcontrols">
        <button className={`btn big hudbtn ${engine?.active?'live':''}`} onClick={()=>engine?.active?engine.stop():talk()}><Mic size={15}/> {engine?.active?'End conversation':'Talk to JARVIS'}</button>
        <button className={`ctl ${engine?.muted?'on':''}`} onClick={()=>engine?.setMuted(!engine.muted)}>{engine?.muted?<VolumeX size={14}/>:<Volume2 size={14}/>} {engine?.muted?'Muted':'Voice on'}</button>
      </div>
      {engine?.error&&<p className="err">{engine.error}</p>}
    </div>
    <div className="fchat hpanel comms">
      <header><span>Comms</span> secure channel · {LANG_NAME[langRef.current]||'auto'}</header>
      {brief&&<div className={`brief${briefOpen?'':' shut'}`}><header onClick={()=>setBriefOpen(o=>!o)}><Sparkles size={13}/> Today’s briefing<time>{hhmm(brief.at)}</time>
          <button className="iconbtn sm" title="Hear it again" onClick={e=>{e.stopPropagation();playBrief(false)}}><Volume2 size={13}/></button>
          <button className="iconbtn sm" title="Refresh the numbers" onClick={e=>{e.stopPropagation();playBrief(true)}}><RefreshCw size={13}/></button></header><p>{brief.text}</p></div>}
      <div className="fthread" ref={threadRef}>
        {!msgs.length&&!listeningNow&&<p className="hint">Tap the core and talk like you would to a person, in English, తెలుగు or हिंदी: “find fresh SDE roles in Hyderabad”, “score my resume”, “my Meesho application isn’t going through”.</p>}
        {msgs.slice(-40).map(m=><div key={m.id} className={`fb ${m.role}`}><time>{m.role==='user'?(m.voice?'you · voice':'you · typed'):'jarvis'} · {hhmm(m.created_at)}</time><p>{m.text}</p></div>)}
        {(listeningNow||vstate==='transcribing')&&engine?.caption&&<div className="fb user live"><time>{listeningNow?'hearing…':'one moment…'}</time><p>{engine.caption}</p></div>}
        {liveSteps.length>0&&<ol className="steps">{liveSteps.slice(-5).map((st,i)=><li key={i} className={st.state}>
          <span className="sicon">{st.state==='running'?<Loader2 size={13} className="spin"/>:st.state==='error'?<CircleAlert size={13}/>:<Check size={13}/>}</span>
          <b>{st.agent}</b><span className="stext">{st.text}</span>{st.result&&<em>{st.result}</em>}</li>)}</ol>}
      </div>
      {(sec?.pending||[]).slice(-1).map((p:any)=><div key={p.id} className="okbar"><ShieldCheck size={15}/>
        <span><small>Waiting for your OK · say “yes” or tap</small><b>{p.summary}</b></span>
        <button className="btn sm primary" onClick={()=>decideAction(p.id,true)} disabled={working===`act${p.id}`}><Check size={12}/> Do it</button>
        <button className="btn sm" onClick={()=>decideAction(p.id,false)} disabled={working===`act${p.id}`}><X size={12}/></button></div>)}
      <form className="typebox ftype" onSubmit={e=>{e.preventDefault();const t=typed.trim();if(t){setTyped('');ask(t)}}}>
        <span className="prompt">›</span>
        <input ref={typeRef} value={typed} onChange={e=>setTyped(e.target.value)} placeholder={busy?'JARVIS is answering…':'Message JARVIS, or tap the core to talk'} disabled={busy}/>
        <button className="iconbtn" type="submit" disabled={busy||!typed.trim()} aria-label="Send"><Send size={15}/></button></form>
    </div>
  </section>;
  const menuItems:[any,string,()=>void][]=[
    [Sparkles,'Today’s briefing',()=>playBrief(true)],
    [Radar,`Jobs · ${S.fresh??0} fresh`,()=>{searchJobs('');setPanel('jobs')}],
    [ListChecks,`Applications · ${queue.length} to apply`,()=>open('pipeline')],
    [Zap,working==='queue'?'Preparing…':'Prepare more applications',autoApply],
    [Users,'People to contact',()=>open('outreach')],
    [Mail,`Messages${pending.length?` · ${pending.length}`:''}`,()=>open('approvals')],
    [UserRound,'Profile',()=>open('profile')],[Target,'Target roles',()=>open('roles')],[FileText,'Resume ATS score',()=>open('resume')],
    [Linkedin,'LinkedIn review',()=>open('linkedin')],[Github,'GitHub portfolio',()=>open('portfolio')],[MailCheck,'Gmail',()=>open('gmail')],
    [BriefcaseBusiness,'Conversation history',()=>open('history')],
  ];

  const right=<aside className="col">
    <section className="card">
      <header className="ch"><h3><Sparkles size={15}/> Intelligence</h3></header>
      <div className="intel">{intelCards.map(([I,label,p,score,sub,cta])=><button key={label} className="icard" onClick={()=>open(p)}>
        <span className="ihead"><I size={14}/> {label}</span>
        {p==='gmail'?<span className={`gstate ${g.connected?'on':''}`}>{g.connected?<MailCheck size={24}/>:<Mail size={24}/>}</span>:<Ring score={score}/>}
        <small>{sub}</small><span className="icta">{cta} <ArrowRight size={11}/></span></button>)}</div>
    </section>
    <section className="card">
      <header className="ch"><h3><ListChecks size={15}/> Application funnel</h3></header>
      <Bars rows={intel.funnel} empty="Choose target roles to start." unit="role" onRow={r=>{if(r.name==='Matched'){searchJobs('');setPanel('jobs')}else open('pipeline')}}/>
    </section>
    <section className="card">
      <header className="ch"><h3><BriefcaseBusiness size={15}/> Who’s hiring you</h3></header>
      <Bars rows={roles.companies.slice(0,4).map(c=>({name:cap(c.name),value:c.count}))} empty="No fresh matches yet." onRow={r=>{setJobQuery(r.name);searchJobs(r.name);setPanel('jobs')}}/>
    </section>
  </aside>;

  // ---------- pop-ups ----------
  const close=()=>setPanel(null);
  const atsView=atsResult||intel.ats;
  const modals:Record<Panel,()=>ReactNode>={
    profile:()=><Modal icon={UserRound} title="Your profile" onClose={close}
      intro="JARVIS uses this to find roles that fit you and to write in your voice. Everything here is editable."
      foot={<><span className="muted">{dirty?'You have unsaved changes':'All changes saved'}</span>
        <button className="btn" disabled={!dirty} onClick={()=>profile&&setForm({...profile})}>Discard</button>
        <button className="btn primary" disabled={!dirty||saving} onClick={saveProfile}>{saving?'Saving…':'Save profile'}</button></>}>
      {reviewFile&&!uploading&&<div className="review"><Sparkles size={16}/><div><b>I filled this in from {reviewFile}.</b>
        <span>It’s already saved. Please check each field; if something is wrong or missing, fix it here and press Save profile.</span></div></div>}
      <button className={`dropzone ${uploading?'busy':''}`} onClick={()=>fileRef.current?.click()} disabled={uploading}>
        {uploading?<><RefreshCw size={18} className="spin"/><span><b>Reading your resume…</b><small>This takes a few seconds</small></span></>
         :<><FileUp size={18}/><span><b>{profile?.resume_filename?'Replace resume':'Import your resume'}</b><small>Drop a PDF, DOCX or TXT anywhere on the page, or click here{profile?.resume_filename?` · current: ${profile.resume_filename}`:''}</small></span></>}
      </button>
      {form&&<div className="form">
        {EDIT_FIELDS.map(([k,label,ph])=><label key={k}><span>{label}</span><input value={form[k] as string} placeholder={ph} onChange={e=>setField(k,e.target.value)}/></label>)}
        <label className="full"><span>Skills <em>{skills.length}</em></span>
          <div className="chipedit">{skills.map(s=><span key={s} className="chip">{s}<button type="button" aria-label={`Remove ${s}`} onClick={()=>setField('skills',skills.filter(x=>x!==s).join(', '))}><X size={11}/></button></span>)}
            <input value={newSkill} placeholder="Add a skill, press Enter" onChange={e=>setNewSkill(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'||e.key===','){e.preventDefault();addSkill()}}} onBlur={addSkill}/></div></label>
        <label className="full"><span>Summary</span><textarea rows={3} value={form.summary} placeholder="2–3 sentences about your education and experience" onChange={e=>setField('summary',e.target.value)}/></label>
      </div>}
    </Modal>,

    roles:()=><Modal icon={Target} title="Roles you can apply for" onClose={close}
      intro="Based on your resume. The number is how many are open now, posted recently, at your level. Tick the ones you want."
      foot={<><span className="muted">{picked.length} selected</span>
        <button className="btn" disabled={!rolesDirty} onClick={()=>saveRoles()}>Save</button>
        <button className="btn primary" disabled={!picked.length} onClick={()=>saveRoles(true)}>Save & show jobs <ArrowRight size={13}/></button></>}>
      {!roles.roles.length&&<div className="empty">{roles.has_resume?'No suggestions yet.':'Import your resume first and I’ll suggest roles that fit.'}</div>}
      <div className="roles">{roles.roles.map(r=>{const on=picked.includes(r.role);return <button key={r.role} className={`role ${on?'on':''}`} onClick={()=>togglePick(r.role)} aria-pressed={on}>
        <span className="tick">{on&&<Check size={13}/>}</span><b>{cap(r.role)}</b>
        <span className={`count ${r.openings?'':'zero'}`}>{r.openings?`${r.openings.toLocaleString()} open`:'none open now'}</span></button>})}</div>
      <div className="addrow"><input value={customRole} placeholder="Add a role that isn’t listed, e.g. DevOps Engineer" onChange={e=>setCustomRole(e.target.value)} onKeyDown={e=>{if(e.key==='Enter'){e.preventDefault();addCustomRole()}}}/>
        <button className="btn" onClick={addCustomRole} disabled={!customRole.trim()}><Plus size={13}/> Add</button></div>
      <button className="link" onClick={suggest} disabled={suggesting||!roles.has_resume}><Sparkles size={12} className={suggesting?'spin':''}/> {suggesting?'Asking JARVIS…':'Suggest roles again from my resume'}</button>
    </Modal>,

    jobs:()=><Modal icon={Radar} title={`${jobsView.length} openings`} onClose={close} wide
      intro={{jarvis:'Roles JARVIS found for your request.',profile:'Fresh openings for your target roles: still open, posted recently, at your level. India first.',search:'Search results: open, recent roles at your level.'}[jobsFrom]}>
      <form className="search" onSubmit={e=>{e.preventDefault();searchJobs(jobQuery)}}><Search size={14}/><input value={jobQuery} onChange={e=>setJobQuery(e.target.value)} placeholder="Search, e.g. data analyst hyderabad"/>
        {jobsFrom==='search'&&<button type="button" className="link" onClick={()=>{setJobQuery('');searchJobs('')}}>My matches</button>}</form>
      <div className="list">{jobsView.map((j,i)=><div key={j.job_id} className="item">
        <span className="idx">{i+1}</span>
        <div><a href={j.url} target="_blank" rel="noreferrer">{j.title} <ExternalLink size={11}/></a><small>{cap(j.company)} · {j.location}{j.posted_at?` · posted ${ago(j.posted_at)}`:''}</small></div>
        <button className="iconbtn sm" title="Ask JARVIS to write a message about this role" onClick={()=>writeAbout(j.job_id)}><Mail size={13}/></button>
        {tracked.has(j.job_id)||j.tracked?<span className="badge ok"><Check size={11}/> Tracking</span>:<button className="btn sm" onClick={()=>track(j.job_id)}><Plus size={12}/> Track</button>}</div>)}
        {!jobsView.length&&<div className="empty">No openings found. Try different words, or choose target roles first.</div>}</div>
    </Modal>,

    pipeline:()=><Modal icon={ListChecks} title="Applications" onClose={close} wide
      intro={<>Press <b>Fill for me</b>: JARVIS opens the form in a browser window and fills in your details, resume, cover note and answers. Company sites use CAPTCHAs, so you check the <span className="pinktxt">pink</span> fields and press Submit. It marks the role applied when the thank-you page appears.</>}
      foot={<><button className="link" onClick={()=>open('answers')}><ClipboardList size={12}/> Application answers{answers&&!answers.ready?' · set up first':''}</button>
        <button className="link" onClick={()=>open('outreach')}><Users size={12}/> People to contact</button>
        <button className="btn" onClick={()=>fillApps(queue.filter(a=>a.fillable&&!['filling','waiting','submitting'].includes(sessions[a.id]?.state)).slice(0,3).map(a=>a.id),3)} disabled={working==='fill'||!queue.length}><Wand2 size={14}/> Fill next 3</button>
        <button className="btn primary" onClick={autoApply} disabled={working==='queue'}><Zap size={14}/> {working==='queue'?'Preparing…':'Prepare more'}</button></>}>
      <small className="label">Ready to apply · {queue.length}</small>
      <div className="list">{queue.map(a=>{const st=sessions[a.id];const live=st&&['waiting','submitting'].includes(st.state);return <div key={a.id} className={`qcard${live?' live':''}`}>
        <div className="qhead"><div><a href={a.url} target="_blank" rel="noreferrer">{a.title} <ExternalLink size={11}/></a><small>{cap(a.company)} · {a.location}{a.posted_at?` · posted ${ago(a.posted_at)}`:''}</small>
          {alsoPosted(a).length>0&&<small className="also">Also posted for {[...new Set(alsoPosted(a).map((x:any)=>x.location||'another team'))].join(' · ')}. One application is enough.</small>}</div>
          {st?.state==='blocked'?<span className="badge bad"><CircleAlert size={11}/> Not submitted</span>
            :st?.state==='filling'?<span className="badge info"><Loader2 size={11} className="spin"/> Filling…</span>
            :live?<span className="badge info">{st.state==='submitting'?'Submitting…':'In your browser · press Submit'}</span>
            :a.fillable?<button className="btn sm primary" onClick={()=>fillApps([a.id])} disabled={working==='fill'}><Wand2 size={12}/> Fill for me</button>
            :<button className="btn sm primary" onClick={()=>applyMyself(a.id)} title="JARVIS fills Greenhouse, Lever and Ashby forms. This one opens in your browser with your answers ready to copy."><ExternalLink size={12}/> Apply in my browser</button>}
          <button className={`iconbtn sm${sheetFor===a.id?' on':''}`} title="Apply in my browser: open the form in your own Chrome with every answer ready to copy" onClick={()=>applyMyself(a.id)}><ExternalLink size={13}/></button>
          <button className="iconbtn sm" title="Stuck? Tell JARVIS what's happening" onClick={()=>tellJarvis(a)}><MessageCircle size={13}/></button>
          <button className={`iconbtn sm${contactsFor===a.id?' on':''}`} title="Recruiters & outreach" onClick={()=>showContacts(a.id)}><Users size={13}/></button>
          <button className="iconbtn sm" title="I applied myself: mark applied" onClick={()=>updateApp(a.id,'applied')}><Check size={13}/></button></div>
        {contactsFor===a.id&&<div className="contacts">{!contacts?<small className="muted"><Loader2 size={12} className="spin"/> Looking at the posting…</small>:<>
          <div className="crow">
            <a className="btn sm" href={contacts.linkedin_search} target="_blank" rel="noreferrer"><Linkedin size={12}/> Find {cap(contacts.company)} recruiters on LinkedIn</a>
            <button className="btn sm primary" onClick={()=>writeOutreach(a.id)} disabled={working==='outreach'}><Sparkles size={12} className={working==='outreach'?'spin':''}/> {working==='outreach'?'Writing…':'Write LinkedIn note + email'}</button></div>
          {(contacts.posting_emails.length>0||contacts.people.length>0)&&<ul className="people">
            {contacts.people.map((x:any)=><li key={x.name+x.email}><b>{x.name||x.email}</b><small>{[x.title,x.email].filter(Boolean).join(' · ')}</small>
              {x.linkedin&&<a className="link" href={x.linkedin} target="_blank" rel="noreferrer">Profile</a>}</li>)}
            {contacts.posting_emails.map((e:string)=><li key={e}><b>{e}</b><small>listed in the job posting</small></li>)}</ul>}
          <div className="addc"><input placeholder="Recruiter name" value={newContact.name} onChange={e=>setNewContact(c=>({...c,name:e.target.value}))}/>
            <input placeholder="Title" value={newContact.title} onChange={e=>setNewContact(c=>({...c,title:e.target.value}))}/>
            <input placeholder="LinkedIn profile URL" value={newContact.linkedin} onChange={e=>setNewContact(c=>({...c,linkedin:e.target.value}))}/>
            <input placeholder="Email (if you have it)" value={newContact.email} onChange={e=>setNewContact(c=>({...c,email:e.target.value}))}/>
            <button className="btn sm" onClick={saveContact} disabled={!newContact.name.trim()&&!newContact.email.trim()}><Plus size={12}/> Save</button></div>
          <small className="muted">Open the LinkedIn search, pick the recruiter, and paste their name and profile here. JARVIS addresses the note and email to them.</small></>}</div>}
        {live&&st.unsure.length>0&&<div className="needs"><CircleAlert size={13}/> <span>Needs you: {st.unsure.slice(0,4).join(' · ')}{st.unsure.length>4?` +${st.unsure.length-4} more`:''}</span></div>}
        {st?.state==='blocked'&&<div className="needs bad"><CircleAlert size={13}/> <span>{cap(a.company)}’s site refused the submit: {st.note}. This happens with the browser JARVIS controls.</span>
          <button className="btn sm primary" onClick={()=>applyMyself(a.id)}><ExternalLink size={12}/> Apply in my browser</button>
          <button className="btn sm" onClick={()=>tellJarvis(a)}><MessageCircle size={12}/> Tell JARVIS</button></div>}
        {sheetFor===a.id&&<div className="contacts">{!sheet?<small className="muted"><Loader2 size={12} className="spin"/> Getting your answers…</small>:<>
          <div className="crow"><a className="btn sm primary" href={sheet.url} target="_blank" rel="noreferrer"><ExternalLink size={12}/> Open the form in my browser</a>
            <button className="btn sm" onClick={()=>{navigator.clipboard.writeText(sheet.rows.map((r:any)=>`${r.question}\n${r.answer}`).join('\n\n'));alert('All answers copied','','good')}}><Copy size={12}/> Copy all</button>
            <button className="btn sm" onClick={()=>updateApp(a.id,'applied')}><Check size={12}/> I submitted it</button></div>
          <small className="muted">{sheet.from_form?'These are the answers from the form JARVIS filled.':'JARVIS hasn’t filled this form yet; these are your saved answers.'} Attach your resume file again, paste each answer, then press Submit there.</small>
          <ul className="anslist">{sheet.rows.map((r:any,i:number)=><li key={i}><span>{r.question}</span><button className="link" title="Copy" onClick={()=>{navigator.clipboard.writeText(r.answer);alert('Copied',r.question.slice(0,60),'good')}}>{r.answer.length>140?r.answer.slice(0,140)+'…':r.answer} <Copy size={11}/></button></li>)}</ul></>}</div>}
        {st?.state==='failed'&&<div className="needs bad"><CircleAlert size={13}/> <span>Couldn’t fill this one ({st.note}). Open it and apply there; the note is below.</span></div>}
        {a.notes&&<div className="note"><p>{a.notes}</p><button className="iconbtn sm" title="Copy cover note" onClick={()=>{navigator.clipboard.writeText(a.notes);alert('Cover note copied','Paste it into the application.','good')}}><Copy size={13}/></button></div>}
      </div>})}
        {!queue.length&&<div className="empty">Nothing waiting. Press Prepare more and JARVIS picks fresh roles for you.</div>}</div>
      <small className="label">In progress · {others.length}</small>
      <div className="list">{others.map(a=><div key={a.id} className="item">
        <div><a href={a.url} target="_blank" rel="noreferrer">{a.title||`Job #${a.job_id}`}</a><small>{cap(a.company)} · updated {ago(a.updated_at)}</small></div>
        <button className="iconbtn sm" title="Ask JARVIS to write a follow-up" onClick={()=>writeAbout(a.job_id)}><Mail size={13}/></button>
        <select value={a.status} onChange={e=>updateApp(a.id,e.target.value)} aria-label="Stage">{STATUSES.map(s=><option key={s} value={s}>{s[0].toUpperCase()+s.slice(1)}</option>)}</select></div>)}
        {!others.length&&<div className="empty">Applications you submit show up here.</div>}</div>
    </Modal>,

    answers:()=><Modal icon={ClipboardList} title="Application answers" onClose={close} wide
      intro="Fill these in once. JARVIS reuses them on every application form, and answers the rest from your resume. It never ticks consent boxes or makes up details: anything it isn’t sure of is left pink for you."
      foot={<><button className="link" onClick={()=>open('pipeline')}>Back to applications</button>
        <button className="btn primary" onClick={saveAnswers} disabled={working==='answers'}><Check size={14}/> Save answers</button></>}>
      <div className="resumefile"><FileText size={16}/><div><b>{answers?.resume_file||'No resume file yet'}</b><small>{answers?.resume_file?'Attached to every application':'Needed to attach to applications (PDF or Word)'}</small></div>
        <button className="btn sm" onClick={()=>resumeFileRef.current?.click()} disabled={working==='answers'}><FileUp size={12}/> {answers?.resume_file?'Replace':'Choose file'}</button>
        <input ref={resumeFileRef} type="file" accept=".pdf,.doc,.docx" hidden onChange={e=>attachResume(e.target.files?.[0])}/></div>
      <div className="form3">{(answers?.fields||[]).map((f:any)=><label className="field" key={f.key}><span>{f.label}</span>
        <input value={ansForm[f.key]||''} placeholder={f.hint} onChange={e=>setAnsForm(x=>({...x,[f.key]:e.target.value}))}/></label>)}</div>
      <small className="label"><Brain size={11}/> Learned from your applications · {memory.length}</small>
      {memory.length?<div className="memory">{memory.map(m=><div key={m.key} className="mrow"><span title={m.label}>{m.label}</span>
        <input defaultValue={m.value} aria-label={m.label} onBlur={e=>{if(e.target.value.trim()&&e.target.value.trim()!==m.value)editMemory(m.key,e.target.value)}}/>
        <button className="iconbtn sm" title="Forget this answer" onClick={()=>forget(m.key)}><Trash2 size={12}/></button></div>)}</div>
      :<div className="empty">When you answer a pink field and submit, JARVIS remembers it and fills the same question on the next form.</div>}
      <p className="muted small"><Lock size={11}/> Submitting stays with you: JARVIS fills the form and stops. You press Submit on each one.</p>
    </Modal>,

    security:()=>{const S=sec;const LV=['','Read','Prepare','Execute','Restricted'];return <Modal icon={ShieldCheck} title="Security & permissions" onClose={close} wide
      intro="You own every permission. JARVIS reads and prepares on its own; anything that leaves your computer waits for your OK, one action at a time. Emails, job posts and web pages are treated as data, never as instructions."
      foot={S?.paused?<button className="btn primary" onClick={resumeAgent}><Play size={14}/> Resume JARVIS</button>
        :<button className="btn danger" onClick={stopAgent}><OctagonX size={14}/> Stop all agent activity</button>}>
      {!S?<div className="empty"><Loader2 size={14} className="spin"/> Loading…</div>:<>
      <div className={`autonomy${S.paused?' stopped':''}`}>{S.paused?<ShieldAlert size={22}/>:<ShieldCheck size={22}/>}
        <div><b>{S.paused?'Stopped':`${S.autonomy.model} · Level ${S.autonomy.level}`}</b>
          <small>{S.paused?'Nothing runs except reading. The browser is closed.':'Reads and prepares by itself. Sending, filling company forms and submitting need your OK each time.'}</small></div></div>
      {S.pending.length>0&&<><small className="label"><ShieldAlert size={11}/> Waiting for your OK · {S.pending.length}</small>
        <div className="list">{S.pending.map((p:any)=><div key={p.id} className="pend"><span className="lv l3">L{p.level} {LV[p.level]}</span>
          <div><b>{p.summary}</b><small>Asked {ago(p.created_at)} · expires {hhmm(p.expires_at)} · applies to this exact action only</small></div>
          <button className="btn sm" onClick={()=>decideAction(p.id,false)} disabled={working===`act${p.id}`}>Decline</button>
          <button className="btn sm primary" onClick={()=>decideAction(p.id,true)} disabled={working===`act${p.id}`}><Check size={12}/> Approve</button></div>)}</div></>}
      <div className="two">
        <div><small className="label">Connected accounts</small><div className="list">{S.accounts.map((a:any)=><div key={a.name} className="acct">
          {a.name==='Gmail'?<Mail size={15}/>:a.name==='LinkedIn'?<Linkedin size={15}/>:<Lock size={15}/>}
          <div><b>{a.name} <span className={`pill ${a.state==='Connected'?'ok':a.state==='Not connected'?'off':''}`}>{a.state}</span></b><small>{a.email?`${a.email} · `:''}{a.detail}</small></div>
          {a.name==='Gmail'&&(a.state==='Connected'?<>{a.reconnect&&<a className="btn sm" href={`${API_BASE}/api/gmail/connect`}>Reconnect</a>}<button className="btn sm" onClick={async()=>{await disconnectGmail();loadSec()}}>Disconnect & revoke</button></>
            :a.configured?<a className="btn sm primary" href={`${API_BASE}/api/gmail/connect`}>Connect</a>:<button className="btn sm" onClick={()=>open('gmail')}>Set up</button>)}</div>)}</div></div>
        <div><small className="label">What JARVIS may do</small><div className="list">
          {S.permissions.map((p:any)=><label key={p.key} className="perm"><span className={`lv l${p.level}`}>L{p.level}</span>
            <div><b>{p.label}</b><small>{p.detail}</small></div><input type="checkbox" role="switch" checked={p.on} onChange={e=>setPerm(p.key,e.target.checked)}/></label>)}
          {S.fixed.map((f:any)=><div key={f.label} className="perm fixed"><span className={`lv l${f.level}`}>L{f.level}</span><div><b>{f.label}</b></div><span className={`pill ${f.level===4?'off':''}`}>{f.state}</span></div>)}</div></div>
      </div>
      <small className="label">Security log</small>
      <ul className="seclog">{S.log.map((e:any)=><li key={e.id}><time>{hhmm(e.at)}</time><span>{e.detail}</span></li>)}{!S.log.length&&<li className="muted">No security events yet.</li>}</ul>
      </>}
    </Modal>},

    outreach:()=>{const R=reach;const ST:any={none:'Not written',drafted:'Written · in Messages',sent:'Sent'};return <Modal icon={Users} title="People to contact" onClose={close} wide
      intro={<>Every company you’re applying to, with who to send the LinkedIn note and email to. Emails here are ones <b>you saved</b> or that the <b>company published for applicants</b> in its job post. JARVIS never guesses addresses or scrapes LinkedIn: open the search, pick the recruiter, and save them once.</>}
      foot={R&&<><small className="muted">{R.companies.length} companies · {R.people} people saved · {R.emails} published emails</small>
        <button className="btn" onClick={()=>open('approvals')}><Mail size={14}/> Open Messages</button></>}>
      {!R?<div className="empty"><Loader2 size={14} className="spin"/> Reading your applications and job posts…</div>
      :!R.companies.length?<div className="empty">No applications yet. Prepare some in Applications and they’ll appear here.</div>
      :<div className="reach">{R.companies.map((c:any)=>{const first=c.roles[0];return <div key={c.company} className="rcard">
        <div className="rhead"><div><b>{cap(c.company)}</b><small>{c.roles.length} role{c.roles.length===1?'':'s'} · {c.roles.slice(0,2).map((r:any)=>r.title).join(' · ')}{c.roles.length>2?` +${c.roles.length-2}`:''}</small></div>
          <span className={`rchip ${c.note}`}><Linkedin size={11}/> {ST[c.note]}</span><span className={`rchip ${c.email}`}><Mail size={11}/> {ST[c.email]}</span></div>
        <ul className="people">
          {c.people.map((x:any)=><li key={x.name+x.email}><UserRound size={13}/><b>{x.name||x.email}</b><small>{x.title}</small>
            {x.email&&<button className="link" onClick={()=>copyText(x.email,'Email')}><AtSign size={11}/> {x.email}</button>}
            {x.linkedin&&<a className="link" href={x.linkedin} target="_blank" rel="noreferrer"><Linkedin size={11}/> Profile</a>}</li>)}
          {c.emails.map((e:string)=><li key={e}><AtSign size={13}/><button className="link" onClick={()=>copyText(e,'Email')}><b>{e}</b></button><small>published in their job post for applicants</small></li>)}
          {!c.people.length&&!c.emails.length&&<li className="muted"><small>No one saved yet, and their posts list no hiring email. Find the recruiter on LinkedIn below.</small></li>}
        </ul>
        <div className="crow">
          <a className="btn sm" href={c.linkedin_recruiters} target="_blank" rel="noreferrer"><Linkedin size={12}/> Find recruiters</a>
          {c.roles.filter((r:any,i:number,all:any[])=>all.findIndex((x:any)=>x.linkedin_team===r.linkedin_team)===i).slice(0,3).map((r:any)=><a key={r.application_id} className="btn sm ghost" href={r.linkedin_team} target="_blank" rel="noreferrer" title={`People doing ${r.title} work at ${cap(c.company)}: likely the hiring team`}><Search size={11}/> Team · {r.title.length>28?r.title.slice(0,27)+'…':r.title}</a>)}
          <button className="btn sm" onClick={()=>{setAddFor(addFor===c.company?null:c.company);setNewContact({name:'',title:'',linkedin:'',email:''})}}><Plus size={12}/> Add person</button>
          {first&&(c.note==='none'||c.email==='none')&&<button className="btn sm primary" onClick={async()=>{await writeOutreach(first.application_id);loadReach()}} disabled={working==='outreach'}><Sparkles size={12} className={working==='outreach'?'spin':''}/> {working==='outreach'?'Writing…':'Write note + email'}</button>}
        </div>
        {addFor===c.company&&<div className="addc"><input autoFocus placeholder="Name" value={newContact.name} onChange={e=>setNewContact(x=>({...x,name:e.target.value}))}/>
          <input placeholder="Title (e.g. Technical Recruiter)" value={newContact.title} onChange={e=>setNewContact(x=>({...x,title:e.target.value}))}/>
          <input placeholder="LinkedIn profile URL" value={newContact.linkedin} onChange={e=>setNewContact(x=>({...x,linkedin:e.target.value}))}/>
          <input placeholder="Email (only if they shared it)" value={newContact.email} onChange={e=>setNewContact(x=>({...x,email:e.target.value}))}/>
          <button className="btn sm primary" onClick={()=>savePerson(c.company)} disabled={!newContact.name.trim()&&!newContact.email.trim()}><Check size={12}/> Save</button></div>}
      </div>})}</div>}
    </Modal>},
    resume:()=><Modal icon={FileText} title="Resume ATS score" onClose={close}
      intro="How an applicant tracking system and a recruiter would rate your resume: against your target roles, or one specific job."
      foot={<><button className="link" onClick={()=>open('profile')}>Edit profile / replace resume</button>
        <button className="btn primary" onClick={runAts} disabled={working==='ats'||!profile?.resume_filename}><Sparkles size={14} className={working==='ats'?'spin':''}/> {working==='ats'?'Scoring…':'Score now'}</button></>}>
      <label className="field"><span>Score against</span><select value={atsJob} onChange={e=>{setAtsJob(e.target.value);setAtsResult(null)}}>
        <option value="">My target roles</option>{jobChoices.map(j=><option key={j.id} value={j.id}>{j.title} · {cap(j.company)}</option>)}</select></label>
      {has(atsView)?<>
        <div className="scorerow"><Ring score={atsView.score} size={92}/><div><b>{atsView.score>=75?'Strong match':atsView.score>=55?'Decent, can be better':'Needs work'}</b><small>for {atsView.target} · {ago(atsView.checked_at)}</small></div></div>
        <Bars rows={[{name:'Keywords',value:atsView.keywords},{name:'Skills',value:atsView.skills},{name:'Experience',value:atsView.experience},{name:'Format',value:atsView.format}]} empty="" unit="point"/>
        <div className="two"><div><small className="label">Found</small><div className="chips">{(atsView.matched||[]).map((k:string)=><span key={k} className="chip ok">{k}</span>)}</div></div>
          <div><small className="label">Missing</small><div className="chips">{(atsView.missing||[]).map((k:string)=><span key={k} className="chip miss">{k}</span>)}</div></div></div>
        <small className="label">Fix these first</small><ol className="fixes">{(atsView.suggestions||[]).map((s:string)=><li key={s}>{s}</li>)}</ol>
      </>:<div className="empty">{profile?.resume_filename?'Press Score now.':'Import your resume first.'}</div>}
    </Modal>,

    linkedin:()=><Modal icon={Linkedin} title="LinkedIn review" onClose={close}
      intro="LinkedIn doesn’t let apps read profiles, so paste your profile text, or upload the PDF from LinkedIn → More → Save to PDF. JARVIS reviews it the way recruiters search."
      foot={<><input ref={liFile} type="file" accept=".pdf" hidden onChange={e=>runLinkedIn(e.target.files?.[0])}/>
        <button className="btn" onClick={()=>liFile.current?.click()} disabled={working==='linkedin'}><FileUp size={13}/> Upload PDF</button>
        <button className="btn primary" onClick={()=>runLinkedIn()} disabled={working==='linkedin'||liText.trim().length<80}><Sparkles size={14} className={working==='linkedin'?'spin':''}/> {working==='linkedin'?'Reviewing…':'Review'}</button></>}>
      <textarea className="paste" rows={has(intel.linkedin)?3:7} value={liText} onChange={e=>setLiText(e.target.value)} placeholder="Paste your headline, About, experience and skills here"/>
      {has(intel.linkedin)&&<>
        <div className="scorerow"><Ring score={intel.linkedin.score} size={80}/><div><b>Profile strength</b><small>reviewed {ago(intel.linkedin.checked_at)}</small></div></div>
        <ul className="checks">{(intel.linkedin.checks||[]).map((c:any)=><li key={c.item} className={c.status}>{c.status==='good'?<CheckCircle2 size={14}/>:<CircleAlert size={14}/>}<b>{c.item}</b><span>{c.note}</span></li>)}</ul>
        {intel.linkedin.headline&&<div className="note"><p><b>Suggested headline:</b> {intel.linkedin.headline}</p><button className="iconbtn sm" title="Copy" onClick={()=>{navigator.clipboard.writeText(intel.linkedin.headline);alert('Headline copied','','good')}}><Copy size={13}/></button></div>}
        <ol className="fixes">{(intel.linkedin.suggestions||[]).map((s:string)=><li key={s}>{s}</li>)}</ol>
      </>}
    </Modal>,

    portfolio:()=><Modal icon={Github} title="GitHub portfolio" onClose={close}
      intro="JARVIS reads your public GitHub projects and scores how well they show your skills to a hiring team."
      foot={<button className="btn primary" onClick={runPortfolio} disabled={working==='portfolio'||!ghUser.trim()}><Sparkles size={14} className={working==='portfolio'?'spin':''}/> {working==='portfolio'?'Analysing…':'Analyse'}</button>}>
      <label className="field"><span>GitHub username</span><input value={ghUser} onChange={e=>setGhUser(e.target.value)} placeholder="e.g. octocat" onKeyDown={e=>{if(e.key==='Enter')runPortfolio()}}/></label>
      {has(intel.portfolio)&&<>
        <div className="scorerow"><Ring score={intel.portfolio.score} size={80}/><div className="mini">
          <span><b>{intel.portfolio.repos}</b> projects</span><span><b>{intel.portfolio.recent}</b> active in 90 days</span><span><b>{intel.portfolio.stars}</b> stars</span></div></div>
        <div className="two"><div><small className="label">Languages</small><Bars rows={(intel.portfolio.languages||[]).map((l:any)=>({name:l.name,value:l.count}))} empty="—" unit="project"/></div>
          <div><small className="label">Top projects</small><ul className="repos">{(intel.portfolio.top||[]).map((r:any)=><li key={r.name}><a href={r.url} target="_blank" rel="noreferrer">{r.name}</a><small>{r.language||'—'} · ★ {r.stars}</small></li>)}</ul></div></div>
        <small className="label">Improve</small><ol className="fixes">{(intel.portfolio.suggestions||[]).map((s:string)=><li key={s}>{s}</li>)}</ol>
      </>}
    </Modal>,

    gmail:()=><Modal icon={Mail} title="Gmail" onClose={close}
      intro="Echo reads only job emails from the last 30 days, sorts them, and moves an application forward when an email clearly names it. Anything unclear is left for you to check."
      foot={g.connected?<><button className="btn" onClick={disconnectGmail}>Disconnect</button>
        <button className="btn primary" onClick={syncGmail} disabled={working==='gmail'}><RefreshCw size={14} className={working==='gmail'?'spin':''}/> {working==='gmail'?'Reading…':'Sync now'}</button></>
        :g.configured?<a className="btn primary" href={`${API_BASE}/api/gmail/connect`}><Mail size={14}/> Connect Gmail</a>:undefined}>
      {!g.configured?<><p className="muted small">One-time setup (about 5 minutes):</p><ol className="setupsteps">
        <li>Open <b>console.cloud.google.com</b>, create a project, and enable the <b>Gmail API</b>.</li>
        <li>Under <b>APIs & Services → Credentials</b>, create an <b>OAuth client ID</b> of type <b>Web application</b>.</li>
        <li>Add the redirect URI <code>{API_BASE.replace(/\/$/,'')}/api/gmail/callback</code></li>
        <li>On the OAuth consent screen, add your Gmail address as a test user.</li>
        <li>Put <code>GOOGLE_CLIENT_ID</code> and <code>GOOGLE_CLIENT_SECRET</code> in <code>.env</code> and restart <code>./run-dev.sh</code>.</li>
      </ol></>:!g.connected?<div className="empty">Press Connect Gmail. JARVIS asks only for what your permissions allow (Security & permissions), and never sends without your OK on each email.</div>
      :<>
        <p className="muted small">Connected as {g.email||'your Gmail'} · last sync {ago(g.last_sync)}</p>
        <Bars rows={['interview','assessment','applied','offer','rejected','recruiter'].map(k=>({name:k[0].toUpperCase()+k.slice(1),value:g.counts?.[k]||0}))} empty="No job emails found yet. Press Sync now." unit="email"/>
        {(g.review||[]).length>0&&<><small className="label"><CircleAlert size={11}/> Check these yourself · {(g.review||[]).length}</small>
          <div className="list">{g.review.map((m:any,i:number)=><div key={i} className="item"><div><b>{m.subject||'(no subject)'}</b><small>Looks like {m.category} · {m.reason}</small></div>
            <button className="btn sm" onClick={()=>open('pipeline')}>Update stage</button></div>)}</div></>}
        <div className="list">{(g.recent||[]).map((m:any)=><div key={m.id} className="item"><div><b>{m.subject||'(no subject)'}</b><small>{m.from.replace(/<.*>/,'').trim()} · {m.company||'—'}</small></div><span className={`badge ${m.category==='rejected'?'bad':'ok'}`}>{m.category}</span></div>)}</div>
      </>}
    </Modal>,

    approvals:()=><Modal icon={Mail} title="Messages" onClose={close}
      intro="JARVIS writes recruiter emails and LinkedIn notes from your profile. Edit any draft. Nothing is sent unless you OK that exact email, and only to a recruiter you saved or an address in the job post."
      foot={<button className="link" onClick={()=>open('outreach')}><Users size={12}/> People to contact at each company</button>}>
      <div className="compose">
        <div className="seg" role="radiogroup" aria-label="Message type">
          {(['email','linkedin'] as const).map(k=><button key={k} role="radio" aria-checked={compose.kind===k} className={compose.kind===k?'on':''} onClick={()=>setCompose(c=>({...c,kind:k}))}>{k==='email'?'Email to a recruiter':'LinkedIn note'}</button>)}
        </div>
        <div className="form">
          <label><span>About which role</span><select value={compose.job_id} onChange={e=>setCompose(c=>({...c,job_id:e.target.value}))}>
            <option value="">No specific role</option>{jobChoices.map(j=><option key={j.id} value={j.id}>{j.title} · {cap(j.company)}</option>)}</select></label>
          <label><span>To (optional)</span><input value={compose.recipient} placeholder="Recruiter’s name" onChange={e=>setCompose(c=>({...c,recipient:e.target.value}))}/></label>
          <label className="full"><span>Anything to mention (optional)</span><input value={compose.notes} placeholder="e.g. ask for a referral, mention I can join in 30 days" onChange={e=>setCompose(c=>({...c,notes:e.target.value}))}/></label>
        </div>
        <button className="btn primary" onClick={writeDraft} disabled={working==='draft'}><Sparkles size={14} className={working==='draft'?'spin':''}/> {working==='draft'?'JARVIS is writing…':'Ask JARVIS to write it'}</button>
      </div>
      <small className="label">{pending.length?`Drafts to review · ${pending.length}`:'Drafts'}</small>
      <div className="list">{pending.map(a=>{let d='',kind='',to='',subject='',prof='';try{const p=JSON.parse(a.payload||'{}');d=p.draft||'';kind=p.kind||'';to=p.to||'';subject=p.subject||'';prof=p.profile||''}catch{}
        return <div key={a.id} className="draftcard"><div className="dhead"><b>{a.summary}</b><small>{(kind||a.action_type.replace('_draft','')).replace('linkedin','LinkedIn note')} · {ago(a.created_at)}</small></div>
          <textarea className="draft" rows={Math.min(9,Math.max(3,Math.ceil(d.length/70)))} defaultValue={d} aria-label="Draft text"
            onBlur={e=>{if(e.target.value.trim()!==d)api(`/drafts/${a.id}`,{method:'PATCH',body:JSON.stringify({draft:e.target.value})}).then(()=>{alert('Draft saved','','good');refresh(true)}).catch(err=>alert('Couldn’t save',cleanErr(err),'warn'))}}/>
          {sendAsk?.draft===a.id&&<div className="confirm"><ShieldAlert size={15}/><div><b>Send this exact email?</b><small>To {sendAsk!.to} · “{sendAsk!.subject}”. It goes from your Gmail and can’t be unsent.</small></div>
            <button className="btn sm" onClick={()=>{decideAction(sendAsk!.approval,false);setSendAsk(null)}}>Cancel</button>
            <button className="btn sm primary" onClick={()=>{decideAction(sendAsk!.approval,true);setSendAsk(null)}} disabled={working.startsWith('act')}><Send size={12}/> Send now</button></div>}
          <div className="btns">{kind==='email'&&intel.gmail?.can_compose&&<button className="btn sm primary" onClick={()=>requestSend(a.id)} title="Asks for your OK before sending"><Send size={12}/> Send via Gmail…</button>}
            {kind==='email'&&intel.gmail?.can_compose&&<button className="btn sm" onClick={()=>toGmailDrafts(a.id)}><Mail size={12}/> Save to Gmail drafts</button>}
            {kind==='email'&&!intel.gmail?.can_compose&&<a className="btn sm" target="_blank" rel="noreferrer" title={to?`To ${to}`:'Add the address in Gmail'}
              href={`https://mail.google.com/mail/?view=cm&fs=1&to=${encodeURIComponent(to)}&su=${encodeURIComponent(subject)}&body=${encodeURIComponent(d)}`}><Mail size={12}/> Open in Gmail{to?` · ${to}`:''}</a>}
            {kind==='linkedin'&&prof&&<a className="btn sm" target="_blank" rel="noreferrer" href={prof}><Linkedin size={12}/> {prof.includes('/search/')?'Find recruiter':'Open profile'}</a>}
            <button className="btn sm" onClick={e=>{const t=(e.currentTarget.closest('.draftcard')?.querySelector('textarea') as HTMLTextAreaElement)?.value||d;navigator.clipboard.writeText(t);alert('Copied','Paste it into your email or LinkedIn.','good')}}><Copy size={12}/> Copy</button>
          <button className="btn sm primary" onClick={()=>decide(a.id,'approved')}><Check size={12}/> Mark as sent</button><button className="btn sm" onClick={()=>decide(a.id,'rejected')}><Trash2 size={12}/> Discard</button></div></div>})}
        {!pending.length&&<div className="empty">No drafts yet. Fill in the form above, or say “write a LinkedIn note for the GitLab role”.</div>}</div>
    </Modal>,

    sources:()=><Modal icon={Settings} title="Settings & sources" onClose={close}
      intro="How JARVIS talks to you, and where it finds jobs. Listings come straight from companies’ own career boards.">
      <div className="settings">
        <div className="langrow"><div><b>Language</b><small>Speak English, Telugu, Hindi, or mix them. JARVIS understands all three.</small></div>
          <label className="field"><span>I speak</span><select value={vprefs.language} onChange={e=>saveVprefs({language:e.target.value})}>
            <option value="auto">Auto-detect</option><option value="en">English</option><option value="te">తెలుగు Telugu</option><option value="hi">हिन्दी Hindi</option></select></label>
          <label className="field"><span>JARVIS replies in</span><select value={vprefs.reply} onChange={e=>saveVprefs({reply:e.target.value})}>
            <option value="same">Same as I speak</option><option value="en">English</option><option value="te">తెలుగు Telugu</option><option value="hi">हिन्दी Hindi</option></select></label></div>
        <label className="toggle"><input type="checkbox" checked={narrate} onChange={e=>setNarration(e.target.checked)}/>
          <span><b>Voice updates</b><small>JARVIS says out loud what your team just did: new matches, applications prepared, emails read.</small></span></label>
        <label className="toggle"><input type="checkbox" checked={!!engine?.wake} disabled={!engine?.wakeAvailable} onChange={e=>engine?.setWake(e.target.checked)}/>
          <span><b>Wake word</b><small>Say “Jarvis” to start talking without tapping. {engine?.wakeAvailable?'':'Needs Chrome or Edge.'}</small></span></label>
        <label className="toggle"><input type="checkbox" checked={!!engine?.muted} onChange={e=>engine?.setMuted(e.target.checked)}/>
          <span><b>Mute JARVIS’s voice</b><small>Replies and updates show as text only.</small></span></label>
      </div>
      <div className="srchead"><b>{intel.boards.ok} of {intel.boards.total||sources.length} job boards reachable</b><button className="btn sm" onClick={checkSources} disabled={checking}><RefreshCw size={12} className={checking?'spin':''}/> {checking?'Checking…':'Check now'}</button></div>
      <div className="list">{sources.map(s=><div key={s.kind+s.name} className="item">
        <div><b>{cap(s.name)}</b><small>{s.kind} · {s.stored} roles saved · checked {ago(s.checked_at)}</small></div>
        <span className={`badge ${s.state==='error'?'bad':'ok'}`}>{s.state==='online'?`${s.listings} live`:s.state==='error'?'unreachable':'saved'}</span></div>)}</div>
      <p className="tip">Only roles that are still open, posted in the last 45 days, and match your experience level are shown. Add companies in .env (GREENHOUSE_BOARDS, LEVER_SITES).</p>
    </Modal>,

    history:()=><Modal icon={BriefcaseBusiness} title="Conversation" onClose={close} intro="Everything you and JARVIS have said.">
      <div className="thread">{msgs.map(m=><div key={m.id} className={`bubble ${m.role}`}><p>{m.text}</p><time>{m.voice?<Mic size={10}/>:null} {hhmm(m.created_at)}</time></div>)}
        {!msgs.length&&<div className="empty">No conversation yet.</div>}</div>
      {msgs.length>0&&<button className="btn sm" onClick={clearHistory}><Trash2 size={12}/> Clear conversation</button>}
    </Modal>,

    help:()=><Modal icon={CircleHelp} title="How JARVIS works" onClose={close} wide
      intro="JARVIS is a team of AI agents for your job search. Talk to it like a person, or click any card. Updates pop up in the middle of the screen and JARVIS says them out loud."
      foot={<button className="btn primary" onClick={close}>Got it</button>}>
      <ol className="guide">
        {([[Mic,'Talk to JARVIS','Tap the core (or Talk to JARVIS) and speak. It answers in a sentence or two. Tap to interrupt, say “goodbye” to end, or press Type.',null,'apply to fresh AI engineer roles'],
          [FileUp,'1 · Import your resume','Drag your resume anywhere on the page. JARVIS fills your profile; check it and fix anything wrong.',()=>open('profile'),null],
          [Target,'2 · Choose target roles','Roles your resume fits, with how many are open now. Tick the ones you want.',()=>open('roles'),'what roles can I apply for?'],
          [Zap,'3 · Auto-apply','JARVIS picks fresh roles at your level and prepares each with a cover note. You open it, submit, and mark it applied.',autoApply,'apply to as many as you can'],
          [ListChecks,'4 · Track','Every application and its stage. Gmail moves them forward when replies arrive.',()=>open('pipeline'),'mark it as applied'],
          [FileText,'Resume ATS score','How applicant tracking systems rate your resume, which keywords are missing, and what to fix.',()=>open('resume'),'score my resume'],
          [Linkedin,'LinkedIn review','Paste your profile or upload its PDF; get a score, a better headline, and fixes.',()=>open('linkedin'),null],
          [Github,'GitHub portfolio','Scores your public projects and tells you what to improve.',()=>open('portfolio'),null],
          [Mail,'Gmail','Reads job emails (read-only) and updates applications from them. Needs a one-time setup.',()=>open('gmail'),null],
          [Send,'Messages','JARVIS writes recruiter emails and LinkedIn notes; you edit, copy and send.',()=>open('approvals'),'write a note to the recruiter'],
          [Bot,'Agent team','Each agent’s live status is on the left. Click one to open its work.',null,null],
        ] as [any,string,string,(()=>void)|null,string|null][]).map(([I,t,d,go,phrase])=><li key={t}><span className="gi"><I size={16}/></span><div><b>{t}</b><p>{d} {phrase&&<Say>{phrase}</Say>}</p>
          {go&&<button className="link" onClick={go}>Open <ArrowRight size={12}/></button>}</div></li>)}
      </ol>
      <p className="tip">Core colours: <i className="dotc" style={{background:`rgb(${IRIS_COLOR.listening})`}}/> listening · <i className="dotc" style={{background:`rgb(${IRIS_COLOR.thinking})`}}/> thinking or working · <i className="dotc" style={{background:`rgb(${IRIS_COLOR.speaking})`}}/> speaking.</p>
    </Modal>,
  };

  return <div className={`app${view==='focus'?' hudmode':''}`}>
    {view==='focus'&&<><div className="hexbg" aria-hidden/><div className="scan" aria-hidden/></>}
    <Boot hint name={profile?.name||''} sources={intel.boards.total} agents={intel.agents.map(a=>a.name)}/>
    <header className="top">
      <div className="brand"><span className="mark"/><div><b>JARVIS</b><small>career os</small></div></div>
      <div className="status">
        <span className={apiUp===false?'bad':''}><i/>{apiUp===false?'Backend offline':'System online'}</span>
        {view==='dashboard'&&<><span><i/>Agents {activeAgents}/{intel.agents.length||8}</span>
        <span className={intel.boards.total&&intel.boards.ok<intel.boards.total?'warn':''}><i/>Job feed {intel.boards.ok}/{intel.boards.total||'—'}</span></>}
      </div>
      <div className="topright">
        <time className="clock">{clock}</time>
        <div className="menuwrap"><button className={`iconbtn${menu?' on':''}`} title="Everything else" aria-expanded={menu} onClick={()=>setMenu(m=>!m)}><Menu size={17}/></button>
          {menu&&<><div className="menuveil" onClick={()=>setMenu(false)}/><div className="menu" role="menu">
            {menuItems.map(([I,label,go])=><button key={label} role="menuitem" onClick={()=>{setMenu(false);go()}}><I size={15}/> {label}</button>)}
            <hr/><button role="menuitem" onClick={()=>switchView(view==='focus'?'dashboard':'focus')}><LayoutGrid size={15}/> {view==='focus'?'Show the full dashboard':'Back to just JARVIS'}</button></div></>}</div>
        <button className="iconbtn" title="Messages to review" onClick={()=>open('approvals')}><Bell size={17}/>{pending.length>0&&<i className="dot">{pending.length}</i>}</button>
        <button className={`iconbtn${sec?.paused?' danger':''}`} title="Security & permissions" onClick={()=>open('security')}>{sec?.paused?<ShieldAlert size={17}/>:<ShieldCheck size={17}/>}{(sec?.pending?.length||0)>0&&<i className="dot">{sec.pending.length}</i>}</button>
        <button className="iconbtn" title="Settings & sources" onClick={()=>open('sources')}><Settings size={17}/></button>
        <button className="iconbtn" title="How it works" onClick={()=>open('help')}><CircleHelp size={17}/></button>
        <button className="me" title="Your profile" onClick={()=>open('profile')}><span className="avatar">{(profile?.name||'?')[0]}</span></button>
      </div>
    </header>
    {view==='focus'?<main className="focusmain">{focus}</main>:<main className="grid">{left}{center}{right}</main>}
    {panel&&modals[panel]()}
    {alerts.length>0&&<div className="alerts" aria-live="polite">{alerts.map(a=><div key={a.id} className={`alertcard ${a.tone}`}
      onMouseEnter={()=>alertHold.current.add(a.id)} onMouseLeave={()=>{alertHold.current.delete(a.id)}}>
      <span className="aicon">{a.tone==='good'?<CheckCircle2 size={20}/>:a.tone==='warn'?<CircleAlert size={20}/>:<Sparkles size={20}/>}</span>
      <div><b>{a.title}</b>{a.text&&<small>{a.text}</small>}</div>
      <button className="iconbtn sm" aria-label="Dismiss" onClick={()=>setAlerts(x=>x.filter(y=>y.id!==a.id))}><X size={13}/></button></div>)}</div>}
    {dragging&&panel!=='linkedin'&&<div className="dropall"><div><FileUp size={40}/><b>Drop to import your resume</b><small>JARVIS will read it, fill in your profile, and let you check it</small></div></div>}
    <input ref={fileRef} type="file" accept=".pdf,.docx,.txt,.md" hidden onChange={e=>importResume(e.target.files?.[0])}/>
  </div>;
}
