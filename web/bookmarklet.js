(async()=>{
const S='__SERVER__',T='__TOKEN__',K='gm_relay_mode';
const direct={
bundle:async q=>{const r=await fetch(S+'/bundle?'+q,{headers:{'X-Token':T}});if(!r.ok)throw new Error('HTTP '+r.status);return r.text()},
api:async(op,args)=>{const r=await fetch(S+'/api',{method:'POST',headers:{'Content-Type':'application/json','X-Token':T},body:JSON.stringify({op,args})});const j=await r.json();if(j.error)throw new Error(j.error);return j.result}};
const relay=()=>new Promise((ok,fail)=>{
const w=window.open(S+'/relay','gm_relay','width=380,height=170');
if(!w)return fail(new Error('Popup blocked - allow popups for this site, then click again'));
const pend={};let n=0;
const send=m=>new Promise((res,rej)=>{const id=++n;pend[id]=[res,rej];w.postMessage({...m,id,token:T},S)});
const t=setTimeout(()=>fail(new Error('Helper window did not answer. The security settings of this site block both ways of reaching the script server, so functions cannot run here. Close the helper window.')),8000);
window.addEventListener('message',e=>{
if(e.source!==w||e.origin!==S)return;const d=e.data||{};
if(d.gmRelayReady){clearTimeout(t);ok({w,bundle:q=>send({kind:'bundle',query:q}),api:(op,args)=>send({kind:'api',op,args})})}
else if(pend[d.gmReply]){const[res,rej]=pend[d.gmReply];delete pend[d.gmReply];d.error?rej(new Error(d.error)):res(d.result)}});
});
const run=(c,t)=>{try{new Function('__gmT',c)(t)}catch(e){if(!(e instanceof EvalError))throw e;
const s=document.createElement('script');s.textContent='(function(__gmT){'+c+'\n})(window.__gmT)';
document.documentElement.appendChild(s);s.remove()}};
const q='url='+encodeURIComponent(location.href);
let tr=window.__gmT,code;
try{
if(tr&&tr.w&&tr.w.closed)tr=null;
if(!tr&&!localStorage.getItem(K)){try{code=await direct.bundle(q);tr=direct}catch(e){localStorage.setItem(K,'1')}}
if(!tr)tr=await relay();
window.__gmT=tr;
run(code||await tr.bundle(q),tr);
}catch(e){alert('Script server: '+e.message+'\n\nIs run_server.bat running?')}
})();void 0
