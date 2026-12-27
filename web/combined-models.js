"use strict";

window.TankCombined = (() => {
  const dialog=document.querySelector("#compositionDialog");
  const form=dialog.querySelector("form");
  const list=dialog.querySelector("#compositionRows");
  const status=form.querySelector(":scope > [role=status]");
  const endpoints=[
    ["chat","Chat Completions"],["responses","Responses"],["completions","Completions"],["vision","Vision"],
    ["embeddings","Embeddings"],["images.generate","Image generation"],["images.edit","Image editing"],
    ["video.generate","Video generation"],["video.edit","Video editing"],["audio.speech","Text to speech"],
    ["audio.transcribe","Speech to text"],["audio.translate","Audio translation"],["decisions","Decisions"],
  ];
  const local=[
    ["local:decisions:rules","Tank rules · built in","decisions"],
    ["local:embeddings:minilm","Local MiniLM","embeddings"],
    ["local:audio:edge-tts","Edge TTS","audio.speech"],["local:audio:pocket-tts","Pocket TTS","audio.speech"],
    ["local:audio:moonshine-tts","Moonshine TTS","audio.speech"],
    ["local:audio:faster-whisper","Faster Whisper","audio.transcribe"],
    ["local:audio:moonshine-en","Moonshine STT","audio.transcribe"],
  ];
  const textTypes=["chat","responses","completions"];
  function field(title,control) {
    const label=document.createElement("label");
    control.setAttribute("aria-label",title);
    label.append(document.createTextNode(title),control);
    return label;
  }
  function button(label,callback){
    const el=document.createElement("button");
    el.type="button";el.className="secondary";el.textContent=label;el.onclick=callback;return el;
  }
  function profileSupports(profile,cap){
    if(cap==="vision")return profile.query_controls?.vision_input===true;
    if(textTypes.includes(cap))return textTypes.includes(profile.capability);
    return profile.capability===cap;
  }
  function draftRow(capability,initial={}){
    const details=document.createElement("details");
    details.className="composition-endpoint";
    const summary=document.createElement("summary");
    const title=endpoints.find(([id])=>id===capability)[1];
    details.append(summary);
    const choices=document.createElement("select");
    choices.add(new Option("Disabled",""));
    for(const p of state.profiles.filter(p=>p.enabled&&(profileSupports(p,capability) || String(p.id)===String(initial.profile_id)))) {
      const label=p.query_controls?.router_component?p.provider_model:p.display_name || p.public_id;
      choices.add(new Option(label+" · "+p.provider_slug+" · "+(cloudCaps[p.capability]||p.capability),"s:"+p.id));
    }
    for(const [id,label,cap] of local)if(cap===capability)choices.add(new Option(label,"s:"+id));
    if(initial.profile_id && ![...choices.options].some(option=>option.value==="s:"+initial.profile_id))
      choices.add(new Option("Existing route","s:"+initial.profile_id));
    choices.add(new Option("Choose an upstream model…","provider"));
    const fields=document.createElement("div");
    fields.className="composition-source-grid";
    const account=document.createElement("select");
    account.add(new Option("Select connection",""));
    for(const row of state.accounts.filter(item=>item.enabled))
      account.add(new Option(row.provider_name+" · "+row.label,row.id));
    const model=document.createElement("input");
    model.type="search";model.maxLength=240;model.placeholder="Find or enter the exact model ID";
    const models=document.createElement("select");
    const when=document.createElement("select");
    for(const [v,label] of Object.entries({auto:"Automatic by model ID",default:"Default route",text:"Text only",image:"Image attached",video:"Video attached",audio:"Audio attached",lora:"LoRA parameters"}))when.add(new Option(label,v));
    when.value=initial.when||"auto";
    const filter=document.createElement("input");
    filter.type="search";filter.placeholder="Search catalog";
    function draw(){
      const shown=entries.filter(r=>r.id.toLowerCase().includes(filter.value.trim().toLowerCase()));
      models.replaceChildren(new Option(shown.length?"Choose from "+shown.length+" models":"No matches — try an exact ID",""),...shown.map(r=>new Option(r.id,r.id)));
      if(shown.some(r=>r.id===model.value))models.value=model.value;
    }
    filter.oninput=draw;
    models.onchange=()=>{model.value=models.value;inputKey.value="";applyEvidence(entries.find(r=>r.id===model.value));update();};
    model.oninput=()=>{models.value=model.value;inputKey.value="";evidence.textContent="Check this ID before saving.";update();};
    const inputKey=document.createElement("input");
    inputKey.placeholder="Detect from schema";
    const keyLabel=field("Image input field",inputKey);
    keyLabel.hidden=!["images.edit","video.edit"].includes(capability);
    const visionMode=document.createElement("select");
    for(const cap of textTypes)visionMode.add(new Option(cloudCaps[cap],cap));
    const visionLabel=field("Upstream vision API",visionMode);
    visionLabel.hidden=capability!=="vision";
    const evidence=document.createElement("small");
    evidence.setAttribute("role","status");
    let entries=[];
    let revision=0;
    function applyEvidence(row){
      if(!row)return;
      if(row.image_fields?.length===1 && !inputKey.value)inputKey.value=row.image_fields[0];
      if(capability==="vision"){
        const fallback=(row.capabilities||[]).find(cap=>textTypes.includes(cap));
        if(fallback)visionMode.value=fallback;
      }
      summary.textContent=title+" · "+model.value;
      evidence.textContent=(row.source||"Provider catalog")+(row.vision===true?" · Vision available":"");
    }
    async function load(refresh=false){
      const tick=++revision;
      models.replaceChildren();entries=[];
      if(!account.value)return;
      evidence.textContent="Loading supported models…";
      try{
        const items=await connectionModels(account.value,false,refresh);
        if(tick!==revision)return;
        entries=items.filter(row=>capability==="vision"?row.vision===true:
          (row.capabilities||[row.capability]).includes(capability));
        filter.value="";draw();
        evidence.textContent=entries.length+" advertised models. You can also enter an exact model ID.";
        applyEvidence(entries.find(row=>row.id===model.value));
      }catch(error){
        if(tick===revision)evidence.textContent=error.message;
      }
    }
    const lookup=button("Look up model",async()=>{
      if(!account.value){evidence.textContent="Select a connection first.";return;}
      if(!model.value.trim()){await load(true);models.focus();return;}
      const tick=++revision, id=model.value.trim();
      const existing=entries.find(row=>row.id===model.value);

      evidence.textContent="Looking up the exact model…";
      try{
        const row=await api(scopedPath("/api/v15/provider-accounts/"+encodeURIComponent(account.value)+
          "/lookup-model?model="+encodeURIComponent(model.value.trim())));
        if(tick!==revision||id!==model.value.trim())return;
        if(capability!=="vision" && !(row.capabilities||[]).includes(capability))
          throw Error("The schema did not confirm this endpoint.");
        if(capability==="vision" && row.vision!==true)throw Error("The schema did not confirm vision input.");
        if(!existing)entries.push(row);draw();applyEvidence(row);
      }catch(error){if(tick===revision)evidence.textContent=(existing?"Catalog match only. ":"")+error.message;}
    });
    account.onchange=()=>{model.value="";inputKey.value="";load();};
    model.onchange=()=>applyEvidence(entries.find(row=>row.id===model.value));
    fields.append(field("Provider connection",account),field("Find model",filter),field("Provider models",models),button("Refresh list",()=>load(true)),field("Exact model ID",model),keyLabel,visionLabel,lookup,evidence);
    details.append(field("Source",choices),fields,field("Use when",when));
    const actions=document.createElement("div");actions.className="formactions";
    const rearrange=delta=>{
      const index=rows.findIndex(([,r])=>r.details===details);
      if(rows[index+delta]?.[0]!==capability)return;
      const [entry]=rows.splice(index,1);rows.splice(index+delta,0,entry);
      list.replaceChildren(...rows.map(([,r])=>r.details));
    };
    actions.append(button("Add route",()=>{
      const index=rows.findIndex(([,r])=>r.details===details);
      const row=draftRow(capability);row.details.open=true;
      rows.splice(index+1,0,[capability,row]);details.after(row.details);
      row.details.scrollIntoView({block:"nearest"});
    }),button("Move up",()=>rearrange(-1)),button("Move down",()=>rearrange(1)),button("Remove route",()=>{
      if(rows.filter(([cap])=>cap===capability).length>1){
        rows=rows.filter(([,r])=>r.details!==details);details.remove();
      }else{choices.value="";update();details.open=false;}
      list.dispatchEvent(new Event("change"));
    }));
    details.append(actions);
    function update(){
      fields.hidden=choices.value!=="provider";
      summary.textContent=title+(choices.value ? " · "+(choices.value==="provider"?model.value || "Choose upstream model":
        choices.selectedOptions[0].textContent):"");
      if(choices.value==="provider" && !account.value && account.options.length>1){account.selectedIndex=1;load();}
    }
    choices.onchange=update;
    if(initial.profile_id)choices.value="s:"+initial.profile_id;
    else if(initial.account && initial.model){
      choices.value="provider";account.value=String(initial.account);model.value=initial.model;
      inputKey.value=initial.image_key||"";if(initial.native_capability)visionMode.value=initial.native_capability;
      load();
    }
    details.open=Boolean(choices.value);
    update();
    return {details,selected:()=>Boolean(choices.value),descriptor:()=>{
      if(!choices.value)return null;
      if(choices.value.startsWith("s:"))return {profile_id:choices.value.slice(2),when:when.value};
      if(!account.value || !model.value.trim())throw Error("Choose a connection and model for "+title+".");
      const row=entries.find(row=>row.id===model.value);
      return {when:when.value,provider_account_id:Number(account.value),provider_model:model.value.trim(),image_key:inputKey.value.trim(),
        native_capability:visionMode.value,vision:row?.vision};
    }};
  }
  let rows=[];
  function open({id=null,alias="",source={}}={}){
    form.reset();status.textContent="";
    const current=state.modelRouters.find(item=>String(item.id)===String(id));
    form.elements.id.value=current?.id || "";
    form.elements.public_id.value=current?.public_id || alias;
    form.elements.image_attachment_route.value=current?.policy?.image_attachment_route || "inherit";
    renderImagePresetChoices();
    form.elements.image_output_profile.value=current?.policy?.image_output_profile || "";
    $("#combinedImageOptions .adminonly").hidden=state.user?.role!=="admin";
    form.elements.ai_routing_enabled.checked=Boolean(current?.ai_routing_enabled);
    rows=endpoints.flatMap(([cap])=>{
      let items=current?(current.bindings[cap]||[]).map(id=>({profile_id:id,when:current.policy?.input_routes?.[cap+":"+id]})):source[cap];
      if(!Array.isArray(items))items=items?[items]:[];
      return (items.length?items:[{}]).map(item=>[cap,draftRow(cap,item)]);
    });
    list.replaceChildren(...rows.map(([,row])=>row.details));
    const updateImageOptions=()=>{
      $("#combinedImageOptions").hidden=!rows.some(([cap,row])=>cap.startsWith("images.") && row.selected());
    };
    list.onchange=updateImageOptions;
    updateImageOptions();
    dialog.querySelector("h2").textContent=current?"Edit model endpoints":"Build a combined model";
    if(!dialog.open)dialog.showModal();
  }
  dialog.querySelector("[data-close-composition]").onclick=()=>dialog.close();
  form.onsubmit=async event=>{
    event.preventDefault();
    const save=form.querySelector('[type="submit"]');save.disabled=true;status.textContent="Verifying selected models…";
    try{
      const sources={};
      for(const [cap,row] of rows){const source=row.descriptor();if(source)(sources[cap]??=[]).push(source);}
      const result=await api("/api/v15/combined-models",{method:"POST",taskLabel:"Save combined model",
        body:scopedBody({id:form.elements.id.value || undefined,public_id:form.elements.public_id.value.trim(),sources,ai_routing_enabled:form.elements.ai_routing_enabled.checked,
          image_attachment_route:form.elements.image_attachment_route.value,
          image_output_profile:form.elements.image_output_profile.value})});
      await loadPrivateData(false);await loadModelCatalog();
      status.textContent=(result.verification||[]).map(x=>x.message).join(" ") || "Saved. Local bindings checked. No inference run.";
      form.elements.id.value=result.id;
      if(result.verification?.some(x=>x.status!=="verified"))return;
      dialog.close();
      toast((result.verification || []).some(row=>row.status!=="verified")?
        "Model saved. Some provider capabilities still need an inference test.":"Model saved with its selected endpoints.");
    }catch(error){status.textContent=error.message;}
    finally{save.disabled=false;}
  };
  dialog.querySelector("[data-combined-test]").onclick=()=>{
    const wanted=form.elements.public_id.value.trim();
    dialog.close();switchPage("playground");
    const models=document.querySelector("#playgroundForm [name=profile_id]");
    const found=[...models.options].find(o=>wanted&&o.textContent.includes(wanted));
    if(found){models.value=found.value;models.dispatchEvent(new Event("change"))}
    else toast("Choose the saved model or route and review the inputs before testing.");
  };
  return {open};
})();

(() => {
  const form=document.querySelector("#vectorStoreForm");
  const path="/api/v15/admin/vector-store";
  const status=form.querySelector("[role=status]");
  form.elements.model.onchange=()=>{
    const local=form.elements.model.value==="local:minilm";
    if(local)form.elements.dimensions.value="384";
    form.elements.dimensions.readOnly=local;
  };
  async function load(){
    try{
      const cfg=await api(path);
      form.elements.model.replaceChildren(...cfg.models.map(model=>new Option(model.label,model.id)));
      form.elements.model.value=cfg.model;form.elements.dimensions.value=cfg.dimensions;
      form.elements.enabled.checked=cfg.enabled;form.elements.cache.checked=cfg.cache;
      form.elements.index_logs.checked=cfg.index_logs;form.elements.compact.checked=cfg.compact;
      form.elements.model.onchange();
      status.textContent=cfg.state+" · Since startup: "+cfg.indexed+" prompts indexed · "+cfg.removed+" older messages omitted · "+cfg.errors+" skipped operations";
    }catch(error){status.textContent=error.message;}
  }
  document.querySelector('[data-panel="vectors"]').addEventListener("click",load);
  form.onsubmit=async event=>{
    event.preventDefault();status.textContent="Checking database and embedding model…";
    const button=form.querySelector('[type="submit"]');button.disabled=true;
    try{
      const result=await api(path,{method:"POST",taskLabel:"Verify vector storage",body:{
        enabled:form.elements.enabled.checked,cache:form.elements.cache.checked,
        model:form.elements.model.value,dimensions:Number(form.elements.dimensions.value),index_logs:form.elements.index_logs.checked,compact:form.elements.compact.checked}});
      await load();
      status.textContent=result.message+" · "+status.textContent;
      if(typeof loadModelCatalog==="function") await loadModelCatalog();
    }catch(error){status.textContent=error.message;}
    finally{button.disabled=false;}
  };
})();
