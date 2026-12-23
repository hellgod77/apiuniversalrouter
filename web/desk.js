"use strict";
window.Desk=(()=>{
  const form=$("#playgroundForm"), dlg=$("#linkDialog"), key=$("#runKey");
  for(const modal of $$("main dialog"))document.body.append(modal);
  const label=cap=>cap==="vision"?"Vision":cloudCaps[cap]||cap;
  const canEdit=()=>state.user && state.user.role!=="viewer";
  const active=()=>state.keys.filter(k=>k.active);
  const granted=(k,id)=>k.grants?.models?.includes(id.toLowerCase());
  const eligible=(k,id)=>granted(k,id)&&(!state.catalog.some(m=>m.id===id&&m.global_model)||k.grants.include_global)&&k.recoverable&&(k.access_scope==="full"||k.inference_enabled);
  const keyName=k=>k.name+" · …"+k.key_suffix;
  const account=()=>selectedOwner()?.username||"";
  const button=(title,fn,primary=false)=>{
    const b=document.createElement("button");b.type="button";b.textContent=title;
    if(!primary)b.className="secondary";
    b.onclick=fn;return b;
  };
  function source(id){
    const p=state.profiles.find(p=>String(p.id)===String(id));
    if(!p)return String(id);
    const a=state.accounts.find(a=>a.id===p.provider_account_id);
    return (a?.label||p.provider_slug)+" / "+p.provider_model;
  }
  function models(){
    const all=new Map();
    for(const t of state.modelRouters){
      const routes=Object.entries(t.bindings||{}).flatMap(([cap,ids])=>ids.map(id=>[cap,source(id),t.policy?.input_routes?.[cap+":"+id]]));
      all.set(t.public_id,{id:t.public_id,kind:"Combined",tree:t,routes,ref:t.enabled?"router:"+t.id:""});
    }
    for(const p of state.profiles){
      if(p.query_controls?.router_component||all.get(p.public_id)?.tree)continue;
      const item=all.get(p.public_id)||{id:p.public_id,kind:"Provider",routes:[],profiles:[]};
      item.profiles.push(p);
      item.routes.push([p.capability,source(p.id),p.enabled?"":"disabled"]);
      if(p.query_controls?.vision_input)item.routes.push(["vision",source(p.id)]);
      if(p.enabled&&!item.ref)item.ref=String(p.id);
      all.set(p.public_id,item);
    }
    for(const m of state.catalog){
      if(all.has(m.id))continue;
      const ref=m.id==="tank-decisions"?"local-decisions":m.id==="sentence-transformers/all-MiniLM-L6-v2"?"local-embedding":
        m.installed&&["audio.speech","audio.transcribe"].includes(m.capability)?localAudioPlaygroundId(m):
        m.installed!==false&&m.capabilities?.some(c=>PLAYGROUND_DEFAULTS[c])?"catalog:"+m.id:"";
      const caps=m.capabilities?.length?m.capabilities:[m.capability||"Model"];
      all.set(m.id,{id:m.id,kind:m.global_model?"Shared":"Catalog",shared:m.global_model,ref,
        routes:caps.map(c=>[c,m.owned_by||m.provider||"Local",m.ready===false?"check engine":""])});
    }
    return [...all.values()];
  }
  function openTest(m,k){
    if(!m?.ref)return;
    state.playgroundProfileId=m.ref;
    TankStudio.openStudio("models");
    renderPlayground();
    if(k&&[...key.options].some(o=>o.value===String(k)))key.value=String(k);
    closeSidebarAfterNavigation();
  }
  function render(){
    const root=$("#modelHubCatalog");root.replaceChildren();
    if(!state.user)return;
    const list=models(), pick=$("#deskKey"), prev=pick.value;
    $("#deskOwner").textContent=account()+" / Model library";
    $("#nConn").textContent=state.accounts.filter(a=>a.enabled).length;
    $("#nRoutes").textContent=state.modelRouters.length;
    $("#nKeys").textContent=active().length;
    pick.replaceChildren(new Option("All API keys",""),new Option("No grants","none"),...active().map(k=>new Option(keyName(k),k.id)));
    pick.value=[...pick.options].some(o=>o.value===prev)?prev:"";
    const q=$("#deskSearch").value.toLowerCase().trim(), cap=$("#deskType").value;
    const shown=list.filter(m=>(!cap||m.routes.some(r=>r[0]===cap))&&
      [m.id,m.kind,...m.routes.flat()].join(" ").toLowerCase().includes(q)&&
      (!pick.value||(pick.value==="none"?!active().some(k=>granted(k,m.id)):active().some(k=>String(k.id)===pick.value&&granted(k,m.id)))));
    $("#deskCount").textContent=shown.length+" of "+list.length+" models";
    if(!shown.length)root.textContent=list.length?"No matches. Change the filters to see more models.":"Start with Create model. You can add your first provider there.";
    for(const m of shown){
      const card=document.createElement("article");card.className="modelCard";
      const keys=active().filter(k=>granted(k,m.id));
      card.innerHTML='<div class="deskHead"><span class="kind">'+esc(m.kind)+'</span><small>'+esc(m.tree?.ai_routing_enabled?"AI routing":m.routes.length+" routes")+'</small></div><h2>'+esc(m.id)+'</h2><div class="pathList">'+
        m.routes.map(([cap,src,when])=>'<div><b>'+esc(label(cap))+'</b><span>'+esc(src)+(when&&when!=="auto"?" · "+esc(when):"")+'</span></div>').join("")+
        '</div><small>'+esc(keys.length?keys.map(keyName).join(", "):"No API key linked")+'</small><div class="formactions"></div>';
      const actions=$(".formactions",card);
      if(canEdit()){
        if(m.ref)actions.append(button("Test",()=>openTest(m,pick.value),true));
        if(m.shared)actions.append(button("Permissions",()=>showModelAccess(null,m.id)));
        else if(m.ref)actions.append(button("API keys",()=>links(m)));
        if(m.tree){
          actions.append(button("Edit routes",()=>TankCombined.open({id:m.tree.id})));
          const rules=button("Rules & limits");rules.dataset.editRouterTree=m.tree.id;actions.append(rules);
        }
        if(m.profiles){
          for(const p of m.profiles){const b=button("Edit "+label(p.capability));b.dataset.editProfile=p.id;actions.append(b);}
          actions.append(button("Combine",()=>TankCombined.open({source:Object.fromEntries(m.profiles.filter(p=>p.enabled).map(p=>[p.capability,{profile_id:p.id}]))})));
        }
        if(!m.ref&&!m.tree&&!m.profiles&&!m.shared){const b=button("Engines");b.dataset.page="local-inference";actions.append(b);}
      }
      actions.append(button("Copy ID",()=>copyText(m.id)));
      root.append(card);
    }
  }
  function links(m,note=""){
    const owner=selectedOwnerId(),status=$("#linkStatus"), create=$("#inlineKey");
    $("#linkContext").textContent=account()+" / "+m.id;
    const client=$("#clientSetup");client.replaceChildren();
    const base=location.origin+window.routerUrl("/v1");
    const address=document.createElement("code");address.textContent=base;
    client.append(address,button("Copy base URL",()=>copyText(base)),button("Copy model ID",()=>copyText(m.id)));
    $("#linkNote").textContent=note||"Link individual keys here. Group access stays in place when a direct link is removed.";
    $("#createClient").open=false;
    create.reset();create.elements.days.value=selectedOwner()?.role==="admin"?-1:60;
    status.textContent="";$("#inlineSecret").textContent="";
    function draw(){
      const area=$("#linkList");area.replaceChildren();
      if(!active().length)area.textContent="Create a key below to test this model.";
      for(const k of active()){
        const row=document.createElement("div");row.className="deskHead";
        const direct=k.grants?.direct.includes(m.id.toLowerCase()), via=granted(k,m.id)&&!direct;
        const info=document.createElement("div");
        info.innerHTML="<b>"+esc(keyName(k))+"</b><small>"+esc([via?"From group":direct?"Linked":"Unlinked",k.inference_enabled?"Inference":k.access_scope,!k.recoverable?"Legacy key":""].filter(Boolean).join(" · "))+"</small>";
        row.append(info);
        if(!via)row.append(button(direct?"Unlink":"Link",async e=>{
          const b=e.currentTarget;b.disabled=true;
          try{
            const data=await api(scopedPath("/api/v15/router-keys/"+k.id+"/link"),{method:"PUT",body:{model:m.id,enabled:!direct}});
            if(owner!==selectedOwnerId())return;
            k.grants=data.access;k.individual_count=data.access.direct.length;
            renderKeys();draw();status.textContent="Access updated.";
          }catch(err){status.textContent=err.message;b.disabled=false;}
        }));
        if(eligible(k,m.id))row.append(button("Test",()=>{dlg.close();openTest(m,k.id)},true));
        else if(via||direct)row.append(button("Permissions",()=>showModelAccess(k.id,m.id)));
        area.append(row);
      }
      $("#linkedTest").disabled=!active().some(k=>eligible(k,m.id));
    }
    create.onsubmit=async e=>{
      e.preventDefault();const f=create.elements,submit=$("button",create);submit.disabled=true;
      try{
        const result=await api("/api/v15/router-keys",{method:"POST",body:scopedBody({name:f.label.value,password:f.password.value,expires_days:Number(f.days.value),access_scope:"full"})});
        if(owner!==selectedOwnerId()||!dlg.open)return;
        $("#inlineSecret").textContent="Copy this key now · "+result.router_key;
        status.textContent="Key created. Link it above to authorize this model.";
        await refreshKeySummary();draw();
      }catch(err){status.textContent=err.message;}
      finally{f.password.value="";submit.disabled=false;}
    };
    dlg.onclose=()=>{$("#inlineSecret").textContent="";create.reset();};
    $("#linkedTest").onclick=()=>{dlg.close();openTest(m)};
    $("#manageAccess").onclick=()=>showModelAccess(null,m.id);
    dlg.oncancel=e=>{if($("button",create).disabled)e.preventDefault()};
    dlg._draw=draw;draw();dlg.showModal();
  }
  modelAccessDialog.addEventListener("close",()=>{if(dlg.open)dlg._draw?.()});
  function test(){
    const f=form.elements, cap=f.capability.value, ref=f.profile_id.value;
    const m=models().find(x=>(ref&&x.ref===ref)||x.profiles?.some(p=>String(p.id)===ref));
    const path=$("#testPath"), draft=!m, prev=key.value;
    $("#testOwner").textContent=account()+" / "+(draft?"Provider draft":"Router test");
    $("#runKeyLabel").hidden=draft;
    const choices=m?active().filter(k=>eligible(k,m.id)):[];
    key.replaceChildren(...choices.map(k=>new Option(keyName(k),k.id)));
    if(choices.some(k=>String(k.id)===prev))key.value=prev;
    path.replaceChildren();
    if(m){
      if(!choices.length){key.add(new Option("No eligible key",""));$("button[type=submit]",form).disabled=true;}
      else if(!(form.querySelector("[type=submit]").dataset.running))form.querySelector("[type=submit]").disabled=!canEdit();
      const text=document.createElement("small");
      text.textContent=m.id+" → "+m.routes.filter(r=>r[0]===cap).map(r=>r[1]).join(" / ");
      path.append(text,button(choices.length?"Manage access":"Link an API key",()=>m.shared?showModelAccess(null,m.id):links(m)));
      if(m.tree)path.append(button("Edit routes",()=>TankCombined.open({id:m.tree.id})));
    }
    for(const name of ["chat_temp","chat_limit","speech_voice"]){
      const el=f[name];el.closest("label").hidden=name==="speech_voice"?cap!=="audio.speech":!["vision","chat","responses","completions"].includes(cap);
    }
    f.attachment.accept=cap==="vision"||cap.startsWith("images.")?"image/*":cap.startsWith("audio.")?"audio/*":"video/*,image/*";
    const details=$(".advancedbuilder",form);
    if(details.dataset.ref!==ref)details.open=!ref;details.dataset.ref=ref;
    for(const el of details.children)if(el.tagName!=="SUMMARY"&&!el.contains(f.payload)&&el!==f.payload.closest("label").nextElementSibling)el.hidden=!draft;
    $("summary",details).textContent=draft?"Provider setup & extra fields":"Extra request fields";
    $("#playgroundTextLabel").textContent=({chat:"Message",vision:"Question about the image",responses:"Message",embeddings:"Text to embed","audio.speech":"Text to speak",decisions:"Input"})[cap]||"Prompt";
    f.save_on_success.closest("label").hidden=!draft||!f.provider_account_id.value;
    const help=$("[data-routing-help]",form);
    help.dataset.routingHelp="testing "+(m?.id||"a draft")+" for "+label(cap)+(m&&!choices.length?" without an eligible router key":"");
  }
  $("#deskType").add(new Option("All operations",""));
  for(const cap of Object.keys(PLAYGROUND_DEFAULTS))$("#deskType").add(new Option(label(cap),cap));
  for(const id of ["deskSearch","deskType","deskKey"])$("#"+id).oninput=render;
  render();if(state.user)test();
  return {render,test,links,models,openTest};
})();
