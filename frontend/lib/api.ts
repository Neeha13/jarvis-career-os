export const API_BASE=process.env.NEXT_PUBLIC_API_URL||'http://localhost:8000';
export async function api<T=any>(path:string,init?:RequestInit):Promise<T>{
 const r=await fetch(`${API_BASE}/api${path}`,{...init,headers:{'Content-Type':'application/json','X-Jarvis':'1',...(init?.headers||{})},cache:'no-store'});
 if(!r.ok)throw new Error(`API ${r.status}: ${await r.text()}`);return r.json();
}
