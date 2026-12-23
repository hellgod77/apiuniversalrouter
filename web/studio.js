"use strict";

window.TankStudio = (() => {
  const node = selector => document.querySelector(selector);
  const all = selector => [...document.querySelectorAll(selector)];
  const apiPath = "/api/v15/audio-library";
  const inventoryPath = "/api/v15/admin/services";
  const feedback = (id, message) => { node(id).textContent = message; };
  const pause = ms => new Promise(resolve => setTimeout(resolve,ms));
  const actions = new Set();
  let audio, user, services=[], outputs=[], audioInfo, embeddings;
  let studio="models", generation=0, loading=false, switching=false;
  function element(name, text, className) {
    const el=document.createElement(name);
    if (className) el.className=className;
    if (text) el.textContent=text;
    return el;
  }
  function button(label, action, secondary=true) {
    const el=element("button",label,secondary?"secondary":"");
    el.type="button";
    el.onclick=action;
    return el;
  }
  function activePanel() {
    if (state.activePage==="playground") return studio;
    if (state.activePage==="workspace") return "voices";
    return "settings";
  }
  function session(account) {
    generation++;
    audio?.destroy();
    audio=null;
    user=account;
    services=[];outputs=[];actions.clear();
    audioInfo=embeddings=null;loading=false;
    for(const id of ["#savedOutputs","#serviceList","#availableEngines","#engineInstallLog pre","#engineFeedback","#libraryFeedback","#decisionResult"])
      node(id).replaceChildren();
    node("#engineInstallLog").hidden=true;
    node("#refreshServices").disabled=false;
    node("#outputSearch").value="";
    node("#outputKind").value="";
    node("#decisionForm").reset();
    node("#decisionRules").replaceChildren();
    addRule("code","coding");
    node("#decisionForm [name=operation]").onchange();
    node("#decisionForm [type=submit]").disabled=account?.role==="viewer";
    for(const selector of ['#page-local-inference [data-panel="engines"]','#page-workspace [data-panel="overview"]']){
      const root=node(selector).closest(".consolepage");
      root.querySelectorAll("[data-panel]").forEach(tab=>tab.classList.toggle("active",tab===node(selector)));
      root.querySelectorAll("[data-work-panel]").forEach(panel=>panel.classList.toggle("active",panel.dataset.workPanel===node(selector).dataset.panel));
    }
    selectStudio("models");
    if (!account) return;
    audio=TankAudio.mount({
      csrf:()=>state.csrf,role:account.role,open:openStudio,current:activePanel,saveButton,
      inventory(value){audioInfo=value;renderEngines();}
    });
  }

  function showMessage(error) {
    if(user)toast(error.message,true);
  }
  function selectStudio(tab) {
    studio=tab;
    all("#page-playground [data-studio]").forEach(item=>{
      item.classList.toggle("active",item.dataset.studio===studio);
      item.setAttribute("aria-pressed",String(item.dataset.studio===studio));
    });
    all("[data-studio-panel]").forEach(panel=>panel.hidden=panel.dataset.studioPanel!==studio);
  }
  async function openStudio(tab,model) {
    if(!user)return;
    selectStudio(tab);
    if(state.activePage!=="playground"){
      switching=true;
      try{switchPage("playground");}finally{switching=false;}
    }
    if(tab==="speech" || tab==="transcribe")await audio.show(tab,model);
  }
  function pageOpened(page) {
    if(!user)return;
    if(page==="local-inference")refreshEngines();
    if(page==="workspace")workspace(node("#page-workspace [data-panel].active")?.dataset.panel);
    if(!switching && page==="playground" && ["speech","transcribe"].includes(studio))audio.show(studio).catch(showMessage);
  }
  function workspace(tab) {
    const privateView=["voices","outputs"].includes(tab);
    node("#adminScopeBar").hidden=privateView || user?.role!=="admin";
    if (tab==="voices")audio?.show("voices").catch(showMessage);
    if (tab==="outputs")loadOutputs().catch(showMessage);
  }
  function engineRow(title, detail, status, ready) {
    const row=element("article",null,"engine-tile");
    const header=element("header");
    const actions=element("div",null,"inline-actions");
    header.append(element("h3",title),element("span",status,"badge "+(ready?"ok":"warn")));
    row.append(header,element("p",detail),actions);
    return {row,actions};
  }
  function renderEngines() {
    if(!user)return;
    const installed=node("#serviceList"),available=node("#availableEngines");
    installed.replaceChildren();available.replaceChildren();
    const admin=user.role==="admin";
    function place(card,isInstalled,slug) {
      if(!admin && !isInstalled)return;
      const target=isInstalled?installed:available;
      for(const b of card.actions.querySelectorAll("button"))b.disabled=actions.has(slug);
      target.append(card.row);
    }
    for(const service of services){
      const whisper=service.slug==="local-whisper";
      const slug=service.slug, online=service.installed && service.health?.online;
      const cached=(audioInfo?.whisper?.models||[]).filter(m=>m.installed||m.loaded).map(m=>m.id+(m.loaded?" (loaded)":""));
      const title=whisper?"Faster Whisper":"Edge TTS";
      const card=engineRow(title,whisper?"Speech recognition"+(cached.length?" · Downloaded: "+cached.join(", "):" · Local processor"):"Speech synthesis · Microsoft online service",
          online?"Online":service.process_running?"Starting":service.installed?"Stopped":"Available",online);
      const action=(label,key)=>button(label,()=>manage(slug,key,title),false);
      if(!service.installed)card.actions.append(action("Install","install"));
      else {
        const running=service.process_running||online;
        card.actions.append(action(running?"Stop":"Start",running?"stop":"start"),
          button("Run test",()=>openStudio(whisper?"transcribe":"speech",whisper?"faster-whisper":"edge-tts").catch(showMessage)),
          button("View log",async()=>{
            try{const data=await api(inventoryPath+"/"+slug+"/log?lines=200");showDetail(title,data.log||"No entries yet.");}
            catch(error){showMessage(error);}
          }));
      }
      if(service.installed) {
        const hint=service.last_error && !online && !service.process_running
          ? "Start failed. Open View log for details."
          : service.desired_state==="running"
            ? "Resumes with the router when audio is enabled."
            : "Stays stopped until you select Start.";
        card.row.append(element("small",hint,"engine-resume"));
      }
      place(card,service.installed,slug);
    }
    if(audioInfo){
      for(const spec of audioInfo.models){
        if(admin && ["edge-tts","faster-whisper"].includes(spec.id))continue;
        if(!admin && spec.enabled===false)continue;
        const speech=spec.capability==="audio.speech";
        const bundled=spec.id.startsWith("moonshine");
        const slug=bundled?"moonshine":spec.id;
        if (bundled && !spec.installed && speech)continue;
        const name=bundled&&!spec.installed?"Moonshine speech and transcription":spec.label;
        const status=!spec.installed?"Available":!spec.enabled?"Disabled":spec.service_status ||
          (audioInfo.worker_running?"Worker online":"Loads on demand");
        const card=engineRow(name,speech?"Text to speech":"Speech recognition",status,spec.ready);
        if(spec.installed){
          card.actions.append(button("Run test",()=>openStudio(speech?"speech":"transcribe",spec.id).catch(showMessage)));
          if(speech && !spec.service_status)card.actions.append(button("My voices",()=>openWorkspace("voices")));
        }else card.actions.append(button("Install",()=>manage(slug,"install",name),false));
        place(card,spec.installed,slug);
      }
    }
    if(embeddings){
      const badge=embeddings.installing?"Installing":embeddings.loaded?"Loaded":embeddings.installed?"Loads on demand":"Available";
      const card=engineRow("MiniLM embeddings","sentence-transformers/all-MiniLM-L6-v2 · 384 dimensions",badge,embeddings.installed);
      if(embeddings.installed)card.actions.append(button("Run test",()=>{
        state.playgroundProfileId="local-embedding";
        openStudio("models");renderPlayground();
      }));
      if(admin){
        card.actions.append(button(embeddings.installed?"Verify installation":"Install",()=>manage("minilm","install","MiniLM")));
        const link=button("Vector settings",()=>{switchPage("admin");node("#page-admin [data-panel=vectors]").click()});
        card.actions.append(link);
      }
      place(card,embeddings.installed,"minilm");
    }
    const count=installed.childElementCount;
    feedback("#engineSummary",loading?"Checking installed engines…":count+" installed · "+services.filter(row=>row.installed && row.health?.online).length+" services online");
    if(!count)installed.append(element("p",loading?"Loading engines…":"No installed engines are available."));
    if(!available.childElementCount)available.append(element("p",loading?"Checking packages…":"All supported packages are installed."));
  }
  async function refreshEngines(force=false) {
    if(!user || loading)return;
    const session=generation;
    loading=true;
    const refresh=node("#refreshServices");
    refresh.disabled=true;
    feedback("#engineSummary","Checking installed engines…");
    const jobs=[audio.ensure(force)];
    if(user.role==="admin")jobs.push(
      api(inventoryPath+"?health=true").then(data=>{if(session===generation)services=data.items||[]}),
      api("/api/v15/admin/embeddings").then(data=>{if(session===generation)embeddings=data}));
    const results=await Promise.allSettled(jobs);
    if(session!==generation)return;
    loading=false;refresh.disabled=false;
    const errors=results.filter(item=>item.status==="rejected").map(item=>item.reason.message);
    feedback("#engineFeedback",errors.join(" ") || audioInfo?.install_error || embeddings?.install_error || "");
    renderEngines();
  }
  async function manage(slug,action,title){
    if(actions.has(slug)||user?.role!=="admin")return;
    const session=generation;
    const label=({install:"Installing ",start:"Starting ",stop:"Stopping "})[action]+title;
    const task=TankTasks.begin(label,{page:"local-inference",tab:"engines"});
    const post=body=>({method:"POST",body,taskLabel:false});
    actions.add(slug);
    feedback("#engineFeedback",label+"…");
    renderEngines();
    try{
      if(slug==="moonshine"||slug==="pocket-tts"||slug==="minilm"){
        const mini=slug==="minilm";
        const path=mini?"/api/v15/admin/embeddings":"/api/local-audio";
        await api(path+"/install",post(mini?{}:{pocket:slug==="pocket-tts"}));
        for(;;){
          await pause(2200);
          if(generation!==session)return;
          const info=await api(path);
          if(info.install_error)throw Error(info.install_error);
          if(!info.installing)break;
          if(mini)task.progress("Downloading and verifying MiniLM…");
          else{
            const log=await api(path+"/install-log");
            task.progress(log.text?.slice(-700) || "Installing audio packages…");
            node("#engineInstallLog").hidden=false;
            feedback("#engineInstallLog pre",log.text);
          }
        }
      }else{
        task.progress("Waiting for the engine manager…");
        await api(inventoryPath+"/"+slug+"/"+action,post({}));
      }
      if(session!==generation)return;
      await refreshEngines(true);
      if(action==="start"){
        for(let attempt=0; attempt<12 && !services.find(row=>row.slug===slug)?.health?.online; attempt++){
          task.progress("Waiting for "+title+" to answer its health check…");
          await pause(1250);
          if(session!==generation)return;
          const fresh=await api(inventoryPath+"?health=true");
          if(session!==generation)return;
          services=fresh.items||[];
        }
        if(!services.find(row=>row.slug===slug)?.health?.online)throw Error("Service started but has not passed its health check. Open its log.");
        await refreshEngines(true);
      }
      task.complete("Done");
      feedback("#engineFeedback",title+" · "+({install:"Installed",start:"Started",stop:"Stopped"})[action]);
      if(action==="install")node("#page-local-inference [data-panel=engines]").click();
      loadModelCatalog().catch(showMessage);
    }catch(error){
      task.fail(error.message);
      if(session===generation)feedback("#engineFeedback",error.message);
    }finally{
      if(session===generation){actions.delete(slug);renderEngines();}
    }
  }

  function openWorkspace(tab) {
    switchPage("workspace");
    node("#page-workspace [data-panel="+tab+"]").click();
  }
  async function loadOutputs(){
    const session=generation;
    feedback("#libraryFeedback","Loading your outputs…");
    try{
      const data=await api(apiPath);
      if(session!==generation)return;
      outputs=data.items;
      renderOutputs();
    }catch(error){
      if(session===generation)feedback("#libraryFeedback",error.message);
    }
  }
  function renderOutputs(){
    const container=node("#savedOutputs");
    const query=node("#outputSearch").value.trim().toLowerCase();
    const kind=node("#outputKind").value;
    container.replaceChildren();
    const visible=outputs.filter(item=>item.mime.startsWith(kind) &&
      (item.label+" "+item.model+" "+item.request_id).toLowerCase().includes(query));
    feedback("#libraryFeedback",outputs.length?visible.length+" of "+outputs.length+" saved":"Enable Save in Workspace on a speech or transcription test to keep the output here.");
    for(const item of visible) {
      const path=apiPath+"/"+encodeURIComponent(item.id);
      const card=element("article",null,"audio-card");
      card.append(element("strong",item.label),element("small",item.model+" · "+new Date(item.created*1000).toLocaleString()));
      if(item.mime.startsWith("audio/")){
        const player=element("audio");
        player.controls=true;player.src=window.routerUrl(path);player.preload="none";
        card.append(player);
      }else{
        const transcript=element("p");
        const load=button("Read transcript",async()=>{
          try{
            const text=await api(path);
            transcript.textContent=text;
            load.remove();
          }catch(error){showMessage(error);}
        });
        card.append(load,transcript);
      }
      const controls=element("div",null,"inline-actions");
      const download=element("a","Download","download-output");
      download.href=window.routerUrl(path+"?download=true");
      download.download="";
      controls.append(download);
      if(user.role!=="viewer")controls.append(button("Delete",async()=>{
        if(!confirm("Delete this saved output?"))return;
        try{
          await api(path,{method:"DELETE",taskLabel:"Delete saved output"});
          await loadOutputs();
        }catch(error){showMessage(error);}
      }));
      card.append(controls);
      container.append(card);
    }
  }
  function saveButton({job,transcript,model,requestId,label,blob}){
    const session=generation;
    const save=button("Save in Workspace",async()=>{
      if(session!==generation || save.disabled)return;
      const data=new FormData();
      if(job)data.append("job",job);
      else if(blob)data.append("file",blob,"audio");
      else data.append("transcript",transcript);
      data.append("model",model || "Playground");
      data.append("label",label || model || "Playground");
      data.append("request_id",requestId||"");
      save.disabled=true;
      save.textContent="Saving…";
      try{
        await api(apiPath,{method:"POST",body:data,taskLabel:"Save Playground output"});
        if(generation!==session)return;
        save.textContent="Saved · Open in Workspace";
        save.onclick=()=>openWorkspace("outputs");
        if(state.activePage==="workspace")await loadOutputs();
        return true;
      }catch(error){
        save.textContent="Save again";
        save.insertAdjacentElement("beforebegin",element("p",error.message,"formerror"));
      }finally{save.disabled=false;}
    });
    return save;
  }

  const decisionForm=node("#decisionForm");
  function addRule(match="",result="") {
    const row=element("div",null,"decision-rule");
    const op=element("select");
    op.setAttribute("aria-label","Comparison");
    op.add(new Option("Contains","contains"));
    op.add(new Option("Equals","equals"));
    op.add(new Option("Starts with","starts_with"));
    const input=(label,value)=>{
      const field=element("input");
      field.placeholder=label;
      field.setAttribute("aria-label",label);
      field.value=value;
      field.maxLength=256;
      return field;
    };
    row.append(op,input("Match text",match),input("Return value",result),button("Remove",()=>row.remove()));
    node("#decisionRules").append(row);
  }
  function decisionPayload(){
    const form=decisionForm.elements;
    const body={model:"tank-decisions",operation:form.operation.value};
    if(body.operation==="validate_route")return {...body,endpoint:form.endpoint.value,capability:form.capability.value};
    const rules=all("#decisionRules .decision-rule").map(row=>{
      const [op,match,result]=row.children;
      return {operator:op.value,match:match.value,result:result.value};
    });
    return {...body,input:form.input.value,rules,default:form.fallback.value};
  }
  decisionForm.elements.operation.onchange=()=>{
    const checking=decisionForm.elements.operation.value==="validate_route";
    node("[data-decision-validation]").hidden=!checking;
    node("[data-decision-choice]").hidden=checking;
  };
  node("#addDecisionRule").onclick=()=>addRule();
  node("#copyDecision").onclick=()=>copyText(JSON.stringify(decisionPayload(),null,2));
  decisionForm.onsubmit=async event=>{
    event.preventDefault();
    const submit=decisionForm.querySelector("[type=submit]");
    const session=generation;
    submit.disabled=true;feedback("#decisionResult","Checking…");
    try{
      const result=await api("/api/v15/playground/run?profile_id=local-decisions",{
        method:"POST",body:{...decisionPayload(),_playground_capability:"decisions"},taskLabel:"Run decision"});
      if(session===generation)feedback("#decisionResult",result.decision+" · "+result.reason);
    }catch(error){if(session===generation)feedback("#decisionResult",error.message);}
    finally{if(session===generation)submit.disabled=false;}
  };

  function init(caps){
    const icons={
      status:"M3 12h4l3-8 4 16 3-8h4",
      endpoints:"M9 7l-5 5 5 5m6-10 5 5-5 5",
      models:"M12 3 2 8l10 5 10-5-10-5ZM2 12l10 5 10-5M2 16l10 5 10-5",
      "local-inference":"M5 5h14v14H5z M9 9h6v6H9z M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3",
      cloud:"M7 18a5 5 0 0 1-1-10 7 7 0 0 1 13 2 4 4 0 0 1-1 8H7Z",
      playground:"M6 3l14 9-14 9Z",
      workspace:"M3 5h7l2 3h9v12H3z M3 11h18",
      logs:"M7 5h14M7 12h14M7 19h14M3 5h.1M3 12h.1M3 19h.1",
      admin:"M12 2 4 5v6q0 7 8 11 8-4 8-11V5L12 2Z M8 12l3 3 5-6"
    };
    for(const tab of all("#primaryTabs button[data-page]")){
      const path=icons[tab.dataset.page];
      if(!path)continue;
      tab.title=tab.textContent.trim();
      const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
      svg.setAttribute("viewBox","0 0 24 24");
      svg.setAttribute("aria-hidden","true");
      const glyph=document.createElementNS(svg.namespaceURI,"path");
      glyph.setAttribute("d",path);
      svg.append(glyph);
      tab.prepend(svg);
    }
    for(const [id,label] of Object.entries(caps)){
      for(const target of ["endpoint","capability"])decisionForm.elements[target].add(new Option(label,id));
    }
    node("#outputSearch").oninput=renderOutputs;
    node("#outputKind").onchange=renderOutputs;
    node("#refreshServices").onclick=()=>refreshEngines(true);
    document.addEventListener("click",event=>{
      const tab=event.target.closest("[data-studio]");
      if(tab)openStudio(tab.dataset.studio).catch(showMessage);
    });
    const form=node("#playgroundForm");
    const op=form.elements.capability;
    function showFields(){
      const image=op.value.startsWith("images.");
      const video=op.value.startsWith("video.");
      const file=op.value==="vision" || image || video || ["audio.translate","audio.transcribe"].includes(op.value);
      const media=image || video;
      const fields={playground_size:media,playground_count:media,attachment:file,
        playground_response_format:media||op.value==="audio.speech",
        playground_text:!["audio.translate","audio.transcribe"].includes(op.value)};
      for(const [name,visible] of Object.entries(fields))form.elements[name].closest("label").hidden=!visible;
      form.elements.save_on_success.closest("label").hidden=Boolean(form.elements.profile_id.value);
      for(const option of form.elements.playground_response_format.options){
        option.hidden=Boolean(option.value) && (op.value==="audio.speech")!==["mp3","wav"].includes(option.value);
      }
    }
    form.addEventListener("change",showFields);
    showFields();
    return showFields;
  }
  return {init,session,pageOpened,workspace,openStudio,saveButton};
})();
