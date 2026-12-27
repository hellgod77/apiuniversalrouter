"use strict";
(()=>{
 const panel=document.getElementById("betaModules");
 document.querySelector("#refreshServices").addEventListener("click",()=>refresh());
 const at=s=>panel.querySelector(s), tasks=new Map();
 const msg=at("[data-beta-status]");
 function button(where,text,fn){
   const b=document.createElement("button");b.type="button";b.className="secondary";b.textContent=text;
   b.onclick=async()=>{b.disabled=true;try{await fn()}catch(e){msg.textContent=e.message}finally{b.disabled=false}};
   where.append(b)
 }
 function row(where,text){
   const d=document.createElement("div"),l=document.createElement("strong");l.textContent=text;d.className="formactions";d.append(l);where.append(d);return d
 }
 const root="/api/v15/admin/localai";
 let busy=false;
 async function post(path,body={}){
   msg.textContent="Starting…";
   const job=await api(path,{method:"POST",body,taskLabel:false});
   if(job.id&&job.status==="running")tasks.set(job.id,window.TankTasks?.begin(job.action,{page:"local-inference"}));
   await refresh()
 }
 async function refresh(){
   if(busy||state.user?.role!=="admin")return;
   busy=true;
   try{
     const [s,modules]=await Promise.all([api(root),api("/api/beta/modules")]);
     msg.textContent=s.version+" · "+(s.running?"Running":s.installed?"Stopped":"Installing or unavailable");
     for(const j of s.jobs){
       if(!tasks.has(j.id)&&j.status==="running")tasks.set(j.id,window.TankTasks?.begin(j.action,{page:"local-inference"}));
       const t=tasks.get(j.id);if(!t)continue;
       if(j.status==="running"){t.progress(j.message);msg.textContent+=" · "+j.message}
       else{if(j.status==="done")t.complete(j.message);else t.fail(j.message);tasks.delete(j.id)}
     }
     const where=at("[data-modules]");where.replaceChildren();
     for(const m of modules.items){
       const line=row(where,m.label+" · "+m.status+(m.healthy?" · Verified":"")+(m.error?" · "+m.error:""));
       const call=(action,body)=>post("/api/beta/modules/"+encodeURIComponent(m.id)+"/"+action,body);
       button(line,m.status==="not installed"?"Install":"Repair",()=>call("install"));
       if(["installed","ready","failed"].includes(m.status)){
         for(const a of ["verify","start","stop",m.enabled?"disable":"enable","uninstall"])button(line,a,()=>{if(a!=="uninstall"||confirm("Uninstall "+m.label+"?"))return call(a)});
         button(line,m.autostart?"Disable autostart":"Start on boot",()=>call("autostart",{enabled:!m.autostart}))
       }
     }
   }catch(e){msg.textContent=e.message}finally{busy=false}
 }
 const buttons=at("[data-runtime]");
 button(buttons,"Refresh",refresh);
 for(const a of ["install","start","stop","update"])button(buttons,a+" runtime",()=>post(root+"/"+a));
 at("[data-gallery-search]").onclick=async()=>{
   const list=at("[data-gallery]");list.textContent="Searching…";
   try{const data=await api("/api/beta/localai/gallery?q="+encodeURIComponent(at("[data-gallery-query]").value));
     list.replaceChildren();for(const m of data.items)if(m.backend)button(row(list,m.id+" · "+m.backend),"Install as chat",()=>post("/api/beta/localai/gallery/install",{model:m.id,capability:"chat"}))
     if(!list.childElementCount)list.textContent="No installable matches."
   }catch(e){list.textContent=e.message}
 };
 new MutationObserver(()=>{if(!panel.closest(".pagepanel").hidden)refresh()}).observe(panel.closest(".pagepanel"),{attributes:true,attributeFilter:["hidden","class"]});
 setInterval(()=>{if(tasks.size||panel.offsetWidth)refresh()},6000);
 refresh()
})();