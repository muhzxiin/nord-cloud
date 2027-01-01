'use strict';
const el=id=>document.getElementById(id);
const node=(name,style,text)=>{
  const n=document.createElement(name);
  if(style)n.className=style;
  if(text!=null)n.textContent=text;
  return n;
};
const size=n=>n>=1e9?(n/1e9).toFixed(2).replace(/0$/,'')+' GB':n>=1e6?(n/1e6).toFixed(1)+' MB':Math.ceil(n/1000)+' KB';
let connected=false;
let token=sessionStorage.getItem('nordcloud')||'', dirs=[], folder, reserve=0, items=[], jobs=[], query='', selected, next=null, notice, generation=0, busy=false, last='', diskGeneration=0;
function toast(message){
  clearTimeout(notice);
  el('toast').textContent=message;el('toast').hidden=false;
  notice=setTimeout(()=>el('toast').hidden=true,4200);
}
function exit(){
  sessionStorage.removeItem('nordcloud');
  connected=false;el('pairing').textContent='';el('tg').textContent='';token='';generation++;diskGeneration++;
  el('confirm').close();el('gate').hidden=false;el('home').hidden=el('jf').hidden=true;
  el('pass').value='';el('term').value='';el('items').replaceChildren();el('jobs').replaceChildren();
  items=[];jobs=[];last='';dirs=[];folder=null;
}
async function api(action,body={}){
  let res;
  try{
    res=await fetch('/api/'+action,{method:'POST',headers:{'Content-Type':'application/json','X-Nord':'1','X-Nord-Session':token},body:JSON.stringify(body),signal:AbortSignal.timeout(30000)});
  }catch{throw Error('Cannot reach your server. Check Tailscale and HomeDroid.')}
  if(res.status===401)exit();
  const result=await res.json();
  if(!res.ok)throw Error(result.error||'Please try again.');
  return result;
}
el('login').onsubmit=async e=>{
  e.preventDefault();el('bad').textContent='';
  try{
    const data=await api('login',{password:el('pass').value});
    el('pass').value='';token=data.session;sessionStorage.setItem('nordcloud',token);home();
  }catch(err){el('bad').textContent=err.message}
};
el('signout').onclick=()=>{api('logout').catch(()=>{});exit()};
function disk(){
  folder=dirs.find(d=>d.path===el('folder').value);
  el('diskerror').hidden=!!folder&&!folder.problem;
  if(!folder||folder.problem){
    el('free').textContent='Check folder';
    el('destination').textContent=folder?.path||'Jellyfin Movies';
    el('diskerror').textContent=folder?.problem||'Choose the Movies folder below.';
  }else{
    el('free').textContent='Telegram storage';
    el('destination').textContent='Jellyfin links · '+folder.path;
  }
}
async function refreshFolders(){
  const id=++diskGeneration;
  try{
    const data=await api('folders');
    if(id!==diskGeneration)return;
    const old=el('folder').value;
    dirs=data.folders;reserve=data.reserve;
    const select=el('folder');select.replaceChildren();select.hidden=dirs.length<=1;
    if(dirs.length>1)select.add(new Option('Choose a Movies folder',''));
    dirs.forEach(d=>select.add(new Option(d.label+' · '+d.path,d.path)));
    if(dirs.some(d=>d.path===old))select.value=old;
    const jf=new URL(location.origin);jf.port=data.jfport;jf.pathname=data.jfbase;
    el('jf').href=jf.href;el('jf').hidden=false;
    disk();
  }catch(err){
    if(id!==diskGeneration)return;
    folder=null;el('folder').hidden=true;el('free').textContent='Check Jellyfin';
    el('destination').textContent='Movies folder unavailable';
    el('diskerror').textContent=err.message+' Tap Refresh to check again.';el('diskerror').hidden=false;
  }
}
el('folder').onchange=disk;
function tab(queue){
  el('videos').classList.toggle('active',!queue);el('downloads').classList.toggle('active',queue);
  el('library').hidden=queue;el('queue').hidden=!queue;
}
el('videos').onclick=()=>{tab(false);refreshFolders()};
el('downloads').onclick=()=>{tab(true);poll()};
function paint(){
  const list=el('items');list.replaceChildren();
  for(const item of items){
    const row=node('div','row'), ext=item.ext.slice(1);
    const tile=node('div','tile '+ext,ext.toUpperCase());
    const text=node('div','copy');
    const label=item.title.replace(/\./g,' ').replace(/_/g,' ');
    const quality=label.match(/\b(2160p|1080p|720p|480p|4K)\b/i);
    text.append(node('b','',label),node('div','meta',[size(item.size),quality?.[0],{torrent:'Torrent',usenet:'Usenet',webdl:'Web'}[item.kind]].filter(Boolean).join(' · ')));
    const take=node('button','take');take.setAttribute('aria-label','Save '+item.title);
    const ongoing=jobs.find(j=>j.key===item.key&&j.state!=='saved');
    if(ongoing){
      take.textContent='…';take.setAttribute('aria-label','View transfer');take.onclick=()=>tab(true);
    }else{
      take.innerHTML='<svg viewBox="0 0 24 24" width="22" height="22" fill="none" aria-hidden="true" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3v12m-5-5 5 5 5-5M4 16v3q0 2 2 2h12q2 0 2-2v-3"/></svg>';
      take.onclick=()=>openModal(item);
    }
    row.append(tile,text,take);list.append(row);
  }
}
async function browse(more=false){
  const g=++generation;
  if(!more){
    query=el('term').value.trim();items=[];next=null;paint();
    el('label').textContent=query?'Search results':'Recent videos';
  }
  el('empty').textContent='Checking TorBox…';el('more').hidden=true;
  try{
    const page=await api('browse',{query,offset:next||0});
    if(g!==generation)return;
    const ids=new Set(items.map(i=>i.key));
    items.push(...page.items.filter(i=>!ids.has(i.key)));next=page.next;
    el('empty').textContent=items.length?'':next?'No ready videos on this page. Try the next page.':'No ready videos found. Check TorBox or try a shorter search.';
    paint();
  }catch(err){if(g===generation)el('empty').textContent=err.message}
  if(g===generation)el('more').hidden=next===null;
}
el('find').onsubmit=e=>{e.preventDefault();el('term').blur();browse()};
el('term').oninput=()=>{if(!el('term').value&&query)browse()};
el('reload').onclick=()=>{refreshFolders();browse();poll()};
el('more').onclick=()=>browse(true);
function openModal(item){
  if(!connected){toast('Connect Telegram first. See the message above My TorBox.');return}
  if(!folder||folder.problem){toast('Check the Jellyfin folder at the top of the page.');window.scrollTo(0,0);return}
  selected={...item,folder:folder.path};
  el('filename').textContent=item.original+(item.group&&item.group!==item.original?' · '+item.group:'');
  el('name').value=item.title;
  el('suffix').textContent='('+item.ext+')';el('where').textContent='Jellyfin link in '+folder.path;
  const count=Math.ceil(item.size/1073741824);
  el('after').textContent=size(item.size)+' · '+count+' Telegram document'+(count===1?'':'s')+' · One Jellyfin entry';
  el('modalerror').textContent='Your server receives and uploads the video. Documents in your private channel will be unencrypted.';
  el('save').disabled=false;el('confirm').showModal();el('dismiss').focus();
}
el('dismiss').onclick=()=>el('confirm').close();
el('send').onsubmit=async e=>{
  e.preventDefault();
  if(el('save').disabled)return;
  el('save').disabled=true;el('modalerror').textContent='';
  try{
    await api('add',{key:selected.key,title:el('name').value,folder:selected.folder});
    el('confirm').close();tab(true);window.scrollTo(0,0);poll();
  }catch(err){el('modalerror').textContent=err.message}
  finally{el('save').disabled=false}
};
function jobButton(label,job,action){
  const b=node('button',action,label);
  b.onclick=async()=>{
    if(action==='cancel'&&!confirm('Stop and remove this job? Documents already posted stay in Telegram. The TorBox original stays in your account.'))return;
    b.disabled=true;
    try{await api(action,{id:job.id});await poll();refreshFolders()}catch(err){toast(err.message)}
    finally{b.disabled=false}
  };return b;
}
function paintQueue(){
  const list=el('jobs');list.replaceChildren();
  const active=jobs.filter(j=>j.state!=='saved'), finished=jobs.filter(j=>j.state==='saved').reverse();
  el('count').hidden=!active.length;el('count').textContent=active.length;
  if(!jobs.length)list.append(node('p','empty','Choose a video in My TorBox to start your first transfer.'));
  for(const j of [...active,...finished]){
    const block=node('div','transfer'),row=node('div','row'),text=node('div','copy');
    text.append(node('b','',j.name),node('div','meta',j.state==='saved'?size(j.size):size(j.done)+' of '+size(j.size)+' · '+Math.floor(j.done*100/j.size)+'%'));
    row.append(text);block.append(row);
    if(j.state==='saved')row.append(node('strong','','Stored ✓'));
    if(j.state==='error')row.append(jobButton('Retry',j,'retry'));
    if(['working','queued','error'].includes(j.state))row.append(jobButton('Cancel',j,'cancel'));
    if(j.state==='working'||j.state==='queued'){
      const meter=node('progress');meter.max=j.size;meter.value=j.done;meter.setAttribute('aria-label','Download progress');block.append(meter);
    }
    block.append(node('div',j.state==='error'?'warn':'meta',j.note));list.append(block);
  }
}
async function poll(){
  if(!token||busy)return;
  busy=true;
  try{
    const data=await api('status'), text=JSON.stringify(data.jobs);
    if(!token)return;
    connected=!!data.ready;
    el('tg').textContent=data.telegram;
    el('pairing').hidden=!data.pairing;
    el('pairing').textContent=data.pairing||'';
    if(text===last)return;
    const changed=jobs.map(j=>j.id+j.state).join()!==data.jobs.map(j=>j.id+j.state).join();
    jobs=data.jobs;last=text;paintQueue();
    if(changed){paint();refreshFolders()}
  }catch(err){if(token)toast(err.message)}
  finally{busy=false}
}
el('scan').onclick=async()=>{
  el('scan').disabled=true;
  try{await api('scan');toast('Jellyfin scan requested.');refreshFolders()}catch(err){toast(err.message)}
  finally{el('scan').disabled=false}
};
async function home(){
  el('gate').hidden=true;el('home').hidden=false;el('tg').textContent='Connecting…';tab(false);
  await poll();if(token){refreshFolders();browse()}
}
async function tick(){
  if(!document.hidden&&token)await poll();
  setTimeout(tick,jobs.some(j=>!['saved','error'].includes(j.state))?2300:(connected?12000:3500));
}
document.addEventListener('visibilitychange',()=>{if(!document.hidden&&token){poll();refreshFolders()}});
if(token)home();else exit();
setTimeout(tick,3500);
el('export').onclick=async()=>{
  try{
    const data=await api('index');
    const a=node('a');a.download='NordCloud-index.json';
    a.href=URL.createObjectURL(new Blob([JSON.stringify(data,null,2)],{type:'application/json'}));
    document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(a.href),30000);
  }catch(err){toast(err.message)}
};
