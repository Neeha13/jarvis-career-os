'use client';
import {useEffect,useRef,useState} from 'react';
import {api,API_BASE} from './api';

/*
 * Conversation-mode voice engine (like a phone call with JARVIS):
 *   listening → (you speak) → transcribing → thinking → speaking → listening …
 * - Mic uses echo cancellation + noise suppression; a small VAD detects when you start and stop talking.
 * - The recorded turn is transcribed by Gemini on the backend (accurate names, Indian English);
 *   the browser's own recognizer, when present, only provides live captions and a fallback transcript.
 * - Replies are spoken with Gemini's natural voice (first sentence is fetched separately so speech starts fast),
 *   falling back to the browser voice. Tap while JARVIS speaks to interrupt.
 * - Say "goodbye" / "that's all" to end; after ~1 minute of silence it pauses (tap or say "Jarvis" to resume).
 */
export type VoiceState='off'|'listening'|'hearing'|'transcribing'|'thinking'|'speaking';

const SILENCE_END_MS=1700;       // pause that ends your turn (long enough to think mid-sentence)
const MIN_SPEECH_MS=250;         // ignore clicks/coughs
const NO_SPEECH_TIMEOUT_MS=15000;// per listen window
const MAX_TURN_MS=60000;
const IDLE_WINDOWS_TO_END=4;    // ~1 minute of silence pauses the conversation
const WAKE=/^\s*(hey |ok |okay )?jarvis\b[,.!?]?\s*/i;
const END=/\b(good ?bye|bye( bye)?|that'?s all|stop listening|end (the )?(conversation|call)|see you|talk (to you )?later)\b/i;

const recognitionCtor=():any=>typeof window==='undefined'?null:((window as any).SpeechRecognition||(window as any).webkitSpeechRecognition||null);
const sentences=(t:string)=>t.match(/[^.!?]+[.!?]+["')\]]*|\S[^.!?]*$/g)?.map(s=>s.trim()).filter(Boolean)||[t];
const blobToB64=(b:Blob)=>new Promise<string>(ok=>{const r=new FileReader();r.onload=()=>ok(String(r.result).split(',')[1]||'');r.readAsDataURL(b)});

type Turn=(text:string,meta:{voice:boolean;english?:string;language?:string})=>Promise<string>;
/** BCP-47 tag for the browser's live captions and fallback voice: what the user chose to speak. */
const LANG_TAG:Record<string,string>={en:'en-IN',te:'te-IN',hi:'hi-IN'};
const scriptLang=(t:string)=>/[\u0C00-\u0C7F]/.test(t)?'te':/[\u0900-\u097F]/.test(t)?'hi':'en';
type Listener=()=>void;

class VoiceEngine{
  state:VoiceState='off';caption='';error='';muted=false;wake=false;wakeAvailable=false;lang='auto';
  heard='';          // the last thing you said, kept on screen after the turn
  paused=false;      // true when the conversation paused itself after a long silence
  level=0; // 0..1 mic or speech level, for animations
  private listeners=new Set<Listener>();
  private stream:MediaStream|null=null;private ctx:AudioContext|null=null;private analyser:AnalyserNode|null=null;
  private raf=0;private recorder:MediaRecorder|null=null;private rec:any=null;private wakeRec:any=null;
  private playing:AudioBufferSourceNode|null=null;private playToken=0;private idleWindows=0;
  constructor(private onTurn:Turn){this.wakeAvailable=!!recognitionCtor()}
  subscribe(l:Listener){this.listeners.add(l);return()=>{this.listeners.delete(l)}}
  private emit(){this.listeners.forEach(l=>l())}
  private set(s:VoiceState,caption?:string){this.state=s;if(caption!==undefined)this.caption=caption;this.emit()}
  get active(){return this.state!=='off'}

  // ---------- session ----------
  async start(){
    if(this.active)return;
    this.error='';this.paused=false;this.stopWake();
    try{await this.openMic()}catch(e:any){this.error=e?.name==='NotAllowedError'?'Microphone permission was denied. Allow it in the browser address bar.':`Microphone unavailable: ${e?.message||e}`;this.set('off');this.resumeWake();return}
    this.idleWindows=0;this.listen();
  }
  stop(){
    this.playToken++;this.playing?.stop();this.playing=null;window.speechSynthesis?.cancel();
    if(this.recorder?.state==='recording'){this.recorder.onstop=null;this.recorder.stop()}
    try{this.rec?.abort()}catch{};this.rec=null;
    this.closeMic();this.set('off','');this.resumeWake();
  }
  toggle(){this.active?this.stop():this.start()}
  /** Tap during speech: stop talking and listen. Tap while listening: end your turn now. */
  interrupt(){
    if(this.state==='speaking'){this.playToken++;this.playing?.stop();this.playing=null;window.speechSynthesis?.cancel();this.listen()}
    else if(this.state==='hearing'||this.state==='listening'){if(this.recorder?.state==='recording')this.recorder.stop()}
  }
  /** Typed input goes through the same brain; spoken back only during a voice session. */
  async sendText(text:string){
    const t=text.trim();if(!t)return;
    const live=this.active;
    if(live){this.playToken++;this.playing?.stop();if(this.recorder?.state==='recording'){this.recorder.onstop=null;this.recorder.stop()}cancelAnimationFrame(this.raf);try{this.rec?.abort()}catch{};this.rec=null}
    this.heard=t;this.set(live?'thinking':this.state,live?t:this.caption);
    const reply=await this.onTurn(t,{voice:false});
    if(live&&this.active)await this.speak(reply,()=>this.listen());
  }

  /** Speak a reply without opening the mic (e.g. after a resume drop). Continues listening if a session is live. */
  async announce(text:string){
    if(this.active){await this.speak(text,()=>this.listen());return}
    await this.speak(text,()=>this.set('off'));
  }

  // ---------- mic ----------
  private async openMic(){
    if(this.stream)return;
    this.stream=await navigator.mediaDevices.getUserMedia({audio:{echoCancellation:true,noiseSuppression:true,autoGainControl:true,channelCount:1}});
    this.ctx=new AudioContext();this.analyser=this.ctx.createAnalyser();this.analyser.fftSize=512;
    this.ctx.createMediaStreamSource(this.stream).connect(this.analyser);
  }
  private closeMic(){cancelAnimationFrame(this.raf);this.stream?.getTracks().forEach(t=>t.stop());this.stream=null;this.ctx?.close();this.ctx=null;this.analyser=null;this.level=0}
  private micLevel(){
    if(!this.analyser)return 0;const buf=new Float32Array(this.analyser.fftSize);this.analyser.getFloatTimeDomainData(buf);
    let sum=0;for(const v of buf)sum+=v*v;return Math.sqrt(sum/buf.length);
  }

  // ---------- one listening turn ----------
  private listen(){
    if(!this.stream||!this.ctx)return this.stop();
    this.set('listening','');
    const mime=['audio/webm;codecs=opus','audio/webm','audio/ogg;codecs=opus','audio/mp4'].find(m=>MediaRecorder.isTypeSupported(m))||'';
    const rec=new MediaRecorder(this.stream,mime?{mimeType:mime}:undefined);this.recorder=rec;const chunks:Blob[]=[];
    rec.ondataavailable=e=>{if(e.data.size)chunks.push(e.data)};
    let live='',spokeMs=0,speaking=false,quietSince=0,floor=0.004,calib=0;const t0=performance.now();
    // live captions + fallback transcript from the browser recognizer, if available
    const R=recognitionCtor();
    if(R){try{const r=new R();this.rec=r;r.lang=LANG_TAG[this.lang]||'en-IN';r.continuous=true;r.interimResults=true;
      r.onresult=(e:any)=>{let t='';for(const x of e.results)t+=x[0].transcript;live=t;this.caption=t.replace(WAKE,'');this.emit()};
      r.onerror=()=>{};r.start()}catch{this.rec=null}}
    let last=performance.now();
    const tick=()=>{
      if(rec.state!=='recording')return;
      const now=performance.now(),dt=now-last;last=now;
      const lvl=this.micLevel();this.level=Math.min(1,lvl*12);
      if(now-t0<300){floor=(floor*calib+lvl)/(++calib)}                       // learn room noise
      const thr=Math.max(0.012,floor*3);
      if(lvl>thr){spokeMs+=dt;quietSince=0;if(!speaking&&spokeMs>MIN_SPEECH_MS){speaking=true;this.set('hearing')}}
      else if(speaking&&!quietSince)quietSince=now;
      const ended=speaking&&quietSince&&now-quietSince>SILENCE_END_MS;
      const idle=!speaking&&now-t0>NO_SPEECH_TIMEOUT_MS;
      if(ended||idle||now-t0>MAX_TURN_MS){rec.stop();return}
      this.raf=requestAnimationFrame(tick);
    };
    rec.onstop=async()=>{
      cancelAnimationFrame(this.raf);this.level=0;try{this.rec?.stop()}catch{};this.rec=null;this.recorder=null;
      if(!speaking){if(++this.idleWindows>=IDLE_WINDOWS_TO_END){this.stop();this.paused=true;this.emit();return}return this.listen()}
      this.idleWindows=0;this.set('transcribing',live.replace(WAKE,''));
      let text='',english='',language='';
      try{const b=new Blob(chunks,{type:rec.mimeType});
        const t=await api<{text:string;english:string;language:string}>('/voice/transcribe',{method:'POST',body:JSON.stringify({audio:await blobToB64(b),mime_type:rec.mimeType})});
        text=t.text;english=t.english;language=t.language}
      catch{text=live}                                                           // Gemini unavailable: use browser transcript
      text=(text||live).replace(WAKE,'').trim();
      if(!this.active)return;
      if(text.length<2)return this.listen();
      this.heard=text;this.set('thinking',text);
      const reply=await this.onTurn(text,{voice:true,english,language});
      if(!this.active)return;
      const bye=END.test(text);
      await this.speak(reply,()=>bye?this.stop():this.listen());
    };
    rec.start(250);this.raf=requestAnimationFrame(tick);
  }

  // ---------- speech out ----------
  async speak(text:string,then:()=>void){
    const token=++this.playToken;
    if(this.muted||!text){then();return}
    this.set('speaking');
    const parts=sentences(text);const chunks=parts.length>1?[parts[0],parts.slice(1).join(' ')]:[text];
    const audio=chunks.map(c=>fetch(`${API_BASE}/api/voice/speak`,{method:'POST',headers:{'Content-Type':'application/json','X-Jarvis':'1'},body:JSON.stringify({text:c})})
      .then(r=>r.ok?r.arrayBuffer():Promise.reject(r.status)));
    audio.forEach(p=>p.catch(()=>{})); // handled below; avoid unhandled-rejection noise
    for(let i=0;i<chunks.length;i++){
      if(token!==this.playToken)return;
      try{await this.playBuffer(await audio[i],token)}catch{await this.browserSpeak(chunks[i],token)}
    }
    if(token===this.playToken)then();
  }
  private async playBuffer(buf:ArrayBuffer,token:number){
    if(!this.ctx)this.ctx=new AudioContext();
    const ctx=this.ctx;if(ctx.state==='suspended')await ctx.resume();
    const audio=await ctx.decodeAudioData(buf.slice(0));if(token!==this.playToken)return;
    const src=ctx.createBufferSource();src.buffer=audio;const an=ctx.createAnalyser();an.fftSize=512;src.connect(an);an.connect(ctx.destination);
    this.playing=src;const data=new Float32Array(an.fftSize);
    const meter=()=>{an.getFloatTimeDomainData(data);let s=0;for(const v of data)s+=v*v;this.level=Math.min(1,Math.sqrt(s/data.length)*6);if(this.playing===src)requestAnimationFrame(meter)};
    await new Promise<void>(done=>{src.onended=()=>{if(this.playing===src)this.playing=null;this.level=0;done()};src.start();meter()});
  }
  private browserSpeak(text:string,token:number){
    return new Promise<void>(done=>{
      const s=window.speechSynthesis;if(!s||token!==this.playToken)return done();
      const u=new SpeechSynthesisUtterance(text);const v=s.getVoices();
      const l=scriptLang(text);u.lang=LANG_TAG[l];  // Telugu/Hindi replies need a Telugu/Hindi voice
      u.voice=l!=='en'?v.find(x=>x.lang.toLowerCase().startsWith(l))||null
        :v.find(x=>/Google UK English Male|Daniel/i.test(x.name))||v.find(x=>x.lang==='en-GB')||v.find(x=>x.lang.startsWith('en'))||null;
      let started=false;const pulse=()=>{if(!started)return;this.level=0.3+Math.random()*0.4;requestAnimationFrame(pulse)};
      u.onstart=()=>{started=true;pulse()};u.onend=u.onerror=()=>{started=false;this.level=0;done()};
      s.speak(u);setTimeout(()=>{if(!started){s.cancel();done()}},2500); // no voices installed
    });
  }

  // ---------- wake word (browser recognizer only) ----------
  setLang(l:string){this.lang=l;this.emit()}
  setWake(on:boolean){this.wake=on;if(on)this.resumeWake();else this.stopWake();this.emit()}
  private resumeWake(){
    if(!this.wake||this.active||this.wakeRec)return;const R=recognitionCtor();if(!R)return;
    const r=new R();this.wakeRec=r;r.lang=navigator.language||'en-IN';r.continuous=true;r.interimResults=false;
    r.onresult=async(e:any)=>{
      const said=e.results[e.results.length-1][0].transcript;if(!/\bjarvis\b/i.test(said))return;
      const rest=said.split(/\bjarvis\b[,.!?]?/i).pop()?.trim()||'';
      this.stopWake();await this.start();
      if(rest.length>3)await this.sendText(rest);
    };
    r.onerror=(e:any)=>{if(e.error==='not-allowed'){this.wake=false;this.error='Microphone permission was denied.';this.emit()}};
    r.onend=()=>{this.wakeRec=null;setTimeout(()=>this.resumeWake(),400)};
    try{r.start()}catch{this.wakeRec=null}
  }
  private stopWake(){const r=this.wakeRec;if(r){r.onend=null;try{r.abort()}catch{};this.wakeRec=null}}
  setMuted(m:boolean){this.muted=m;if(m){this.playToken++;this.playing?.stop();window.speechSynthesis?.cancel()}this.emit()}
  dispose(){this.stop();this.stopWake();this.listeners.clear()}
}

/** React binding: re-renders on every engine change; levelRef feeds the orb/waveform animations. */
export function useVoice(onTurn:Turn){
  const turnRef=useRef(onTurn);turnRef.current=onTurn;
  const ref=useRef<VoiceEngine|null>(null);
  const [,force]=useState(0);
  const [ready,setReady]=useState(false);
  useEffect(()=>{
    const e=new VoiceEngine((t,m)=>turnRef.current(t,m));ref.current=e;setReady(true);
    const off=e.subscribe(()=>force(n=>n+1));window.speechSynthesis?.getVoices();
    return()=>{off();e.dispose();ref.current=null};
  },[]);
  const levelRef=useRef(0);
  useEffect(()=>{let raf=0;const t=()=>{levelRef.current=ref.current?.level??0;raf=requestAnimationFrame(t)};t();return()=>cancelAnimationFrame(raf)},[]);
  return {engine:ready?ref.current:null,levelRef};
}
