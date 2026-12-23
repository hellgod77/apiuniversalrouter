"use strict";

window.TankAudio = {
  mount(options) {
    const listener = new AbortController();
    const roots = ["localAudio","speechStudio","transcriptStudio","voiceWorkspace"].map(id=>document.getElementById(id));
    const [settingsRoot,speechRoot,transcriptRoot,voiceRoot]=roots;
    const fragment=document.createElement("template");
    const base = options.basePath || window.TANK_PUBLIC_BASE || window.TANK_CONFIG?.basePath || '';
    const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const modelNames = {'moonshine-en':'Moonshine STT','moonshine-tts':'Moonshine TTS','pocket-tts':'Pocket TTS','edge-tts':'OpenAI Edge TTS','faster-whisper':'Faster Whisper'};
    fragment.innerHTML=`
      <section data-audio-panel="speech">
        <div class="subsectionhead"><h2>Generate speech</h2><button class="secondary" type="button" data-open-work-panel="voices">My voices</button></div><form data-audio="speech-form" class="form-grid">
          <label>Speech model<select name="model"><option value="moonshine-tts">Moonshine TTS</option><option value="pocket-tts">Pocket TTS</option><option value="edge-tts">OpenAI Edge TTS</option></select></label>
          <label>Voice for this model<select name="voice"></select></label>
          <label>Run speech on<select name="device"><option value="default">Use saved speech processor</option></select></label>
          <label class="wide">Text<textarea name="input" rows="4" required>Hello, this is a voice preview from the model router.</textarea></label>
          <label class="save-output"><input type="checkbox" checked data-save-sample> Save in Workspace</label>
          <button type="submit" disabled>Generate preview</button>
        </form><p data-audio="voice-help" class="muted"></p><p data-audio="tts-device-help"></p><div data-audio="speech-result"></div>
        <div class="subsectionhead"><h2>Available voices</h2><button type="button" data-audio="discover" class="secondary">Refresh voice catalog</button></div><label>Filter voices<input data-audio="voice-search" type="search" placeholder="Name, language or voice ID"></label><div data-audio="catalog" class="audio-cards"></div><p data-audio="catalog-count" class="muted"></p>
      </section>
      <section data-audio-panel="transcribe" hidden>
        <h2>Transcribe a recording</h2><form data-audio="stt-form" class="form-grid">
          <label>Recognition model<select name="model"><option value="moonshine-en">Moonshine STT</option><option value="faster-whisper">Faster Whisper</option></select></label>
          <label data-whisper-control>Whisper size / version<select name="whisper_model"></select></label>
          <label data-whisper-control>Run recognition on<select name="device"></select></label>
          <label data-whisper-control>Memory / precision<select name="compute_type"></select></label>
          <label>Recording<input name="file" type="file" accept="audio/*" required></label>
          <label class="save-output"><input type="checkbox" checked data-save-sample> Save in Workspace</label>
          <button type="submit" disabled>Transcribe</button>
        </form><p data-audio="whisper-help"></p><div data-audio="transcript"></div>
      </section>
      <section data-audio-panel="voices" hidden>
        <div class="subsectionhead"><h2>Private voices</h2><button type="button" data-page="playground" data-studio="speech">Open speech test</button></div>
        <p>Use a private recording with Pocket TTS or Moonshine. Copy its ID to use it in an API client.</p>
        <div data-audio="voices" class="audio-cards"></div>
        <details><summary>Add a private voice</summary><form data-audio="voice-form" class="form-grid">
          <label>Unique voice name<input name="label" required maxlength="80" placeholder="My narration voice"></label>
          <label>Clean recording, 2–30 seconds<input name="file" type="file" accept="audio/*" required></label>
          <label class="wide">Words spoken in the sample (optional)<textarea name="reference_text" rows="2"></textarea></label>
          <label class="wide"><input name="consent" type="checkbox" required> This is my voice, or I have permission to clone it.</label><button>Save private voice</button>
        </form></details>
        <details><summary>Removed voices · restore if needed</summary><p>Removed voices disappear from clients and cannot be used. Their encrypted reference recordings remain available here for recovery.</p><div data-audio="removed" class="audio-cards"></div></details>
      </section>
      <section data-audio-panel="settings" hidden>
        <div class="subsectionhead"><h2>Speech and transcription defaults</h2>
          <button type="button" class="secondary" data-audio="unload">Unload shared audio worker</button></div><form data-audio="settings" class="form-grid">
          <label><input name="enabled" type="checkbox"> Enable local audio</label>
          <label>Default STT · speech recognition<select name="stt_model"><option value="moonshine-en">Moonshine STT</option><option value="faster-whisper">Faster Whisper</option></select></label>
          <label>Recognition language<select name="stt_language"></select></label>
          <label>Default TTS · speech generation<select name="tts_model"><option value="moonshine-tts">Moonshine TTS</option><option value="pocket-tts">Pocket TTS</option><option value="edge-tts">OpenAI Edge TTS</option></select></label>
          <label>Speech language<select name="tts_language"></select></label><label>Default voice<select name="voice"></select></label>
          <label>Pocket TTS processor<select name="tts_device"></select></label>
          <label>Default Whisper size / version<select name="whisper_model"></select></label>
          <label>STT · Whisper processor<select name="whisper_device"></select></label>
          <label>STT · Whisper memory / precision<select name="whisper_compute_type"></select></label>
          <label>CPU effort<select name="threads"></select></label>
          <label>Largest audio upload<select name="max_upload_mb"></select></label>
          <label>Longest recording<select name="max_audio_seconds"></select></label>
          <label>Longest speech text<select name="max_text_chars"></select></label>
          <label>How long to wait for audio<select name="worker_timeout_seconds"></select></label><button>Save defaults · administrator</button>
        </form>

        <h2>Pocket TTS cloning access</h2><p>Built-in voices and cloning weights are separate. First <a href="https://huggingface.co/kyutai/pocket-tts" target="_blank" rel="noopener">accept the model's terms on Hugging Face</a>. Then save a read token belonging to that account. The token is encrypted and never shown to clients.</p>
        <p data-audio="hf-status"></p><form data-audio="hf-form" class="form-grid"><label>Hugging Face read token<input type="password" name="token" autocomplete="new-password" placeholder="hf_…"></label><button>Save access · administrator</button></form>

      </section>`;
    const panels = {settings:settingsRoot, speech:speechRoot, transcribe:transcriptRoot, voices:voiceRoot};
    for (const [name,root] of Object.entries(panels)) {
      const panel = fragment.content.querySelector('[data-audio-panel="'+name+'"]');
      panel.hidden=false;
      panel.className="studio-sheet";
      const status=document.createElement("p");
      status.setAttribute("role","status");
      status.className="studio-status";
      panel.prepend(status);
      root.replaceChildren(panel);
    }
    function find(name) {
      for (const root of roots) {
        const element=root.querySelector('[data-audio="'+name+'"]');
        if (element) return element;
      }
    }
    const report=(name,message)=>{
      if(listener.signal.aborted)return;
      panels[name].querySelector(".studio-status").textContent=message;
    };
    const notice=message=>report(options.current(),message);
    let pending=null,loaded=false;
    const readOnly=options.role==="viewer";
    find("discover").hidden=options.role!=="admin";
    find("voice-form").closest("details").hidden=readOnly;
    let knownVoices=[], edgeVoices=[], selectedVoice='', runtimeOptions=null, currentSettings=null, firstLoad=true;
    const numericSettings=new Set(['threads','max_upload_mb','max_audio_seconds','max_text_chars','worker_timeout_seconds']);
    function choices(field,items,selected){const previous=selected??field.value;field.replaceChildren();items.forEach(([value,label,disabled])=>{const option=document.createElement('option');option.value=String(value);option.textContent=label;option.disabled=Boolean(disabled);field.append(option)});field.value=String(previous);if(!field.value||field.selectedOptions[0]?.disabled)field.selectedIndex=[...field.options].findIndex(o=>!o.disabled)}
    const languages=[['en','English'],['es','Spanish'],['fr','French'],['de','German'],['it','Italian'],['pt','Portuguese'],['nl','Dutch'],['ja','Japanese'],['ko','Korean'],['zh','Chinese'],['ar','Arabic'],['hi','Hindi']];
    const defaultsForm=find('settings');
    ['stt_language','tts_language'].forEach(name=>choices(defaultsForm.elements[name],languages,'en'));
    choices(defaultsForm.elements.threads,[[1,'Light — 1 CPU thread'],[2,'Balanced — 2 CPU threads'],[4,'Faster — 4 CPU threads'],[6,'High — 6 CPU threads'],[8,'Maximum — 8 CPU threads']],2);
    choices(defaultsForm.elements.max_upload_mb,[10,25,50,100].map(n=>[n,n+' MB']),25);
    choices(defaultsForm.elements.max_audio_seconds,[[60,'1 minute'],[300,'5 minutes'],[600,'10 minutes'],[1800,'30 minutes'],[3600,'1 hour']],600);
    choices(defaultsForm.elements.max_text_chars,[1000,2000,4000,8000,20000].map(n=>[n,n.toLocaleString()+' characters']),4000);
    choices(defaultsForm.elements.worker_timeout_seconds,[[60,'1 minute'],[180,'3 minutes'],[300,'5 minutes'],[600,'10 minutes'],[900,'15 minutes'],[1800,'30 minutes'],[3600,'1 hour']],900);
    function whisperLabel(model){const id=model.id;const tier=id.includes('tiny')?'Fastest / lowest memory':id.includes('base')?'Fast / light':id.includes('small')?'Balanced':id.includes('medium')?'More accurate / slower':'Highest accuracy / largest';return id+' — '+tier+(model.installed?' · downloaded':' · downloads on first use')}
    function deviceChoices(){const available=Boolean(runtimeOptions?.whisper?.hardware?.nvidia_available);return [['default','Use saved server choice'],['cpu','CPU — normal processor'],['cuda',available?'NVIDIA GPU — accelerated':'NVIDIA GPU — not available',!available]]}
    function precisionChoices(device){const hardware=runtimeOptions?.whisper?.hardware||{};if(device==='default')device=runtimeOptions?.whisper?.defaults?.device;const types=device==='cuda'?hardware.cuda_compute_types:hardware.cpu_compute_types;const labels={int8:'Low memory — 8-bit',int8_float32:'Low memory — 8-bit / CPU',int8_float16:'Low memory — 8-bit / GPU',float16:'GPU balanced — 16-bit',float32:'Full precision — more memory',bfloat16:'GPU alternative — bfloat16',int8_bfloat16:'Low memory — 8-bit / bfloat16'};return [['default','Automatic — recommended'],...(types||[]).map(v=>[v,labels[v]||v])]}
    function refreshWhisperControls(){const form=find('stt-form'),enabled=form.elements.model.value==='faster-whisper';transcriptRoot.querySelectorAll('[data-whisper-control]').forEach(label=>{label.hidden=!enabled;label.querySelector('select').disabled=!enabled});choices(form.elements.compute_type,precisionChoices(form.elements.device.value));find('whisper-help').textContent=!enabled?'Moonshine uses CPU in this bundled runtime.':runtimeOptions?.whisper?.error||runtimeOptions?.whisper?.hardware?.cuda_diagnostic||'Choose a Whisper model. Models marked “downloads on first use” are not installed yet; running them starts that download. NVIDIA appears only when this Whisper runtime detects it.'}
    function refreshTtsDevice(){const form=find('speech-form'),pocket=form.elements.model.value==='pocket-tts',available=Boolean(runtimeOptions?.hardware?.pocket_nvidia_available);choices(form.elements.device,[['default','Use saved speech processor'],['cpu','CPU — normal processor'],['cuda',available?'NVIDIA GPU — experimental':'NVIDIA GPU — not available',!available]]);form.elements.device.disabled=!pocket;find('tts-device-help').textContent=form.elements.model.value==='edge-tts'?'Online speech — your local CPU/GPU is not used.':pocket?(runtimeOptions?.hardware?.pocket_cuda_diagnostic||'Pocket NVIDIA mode is experimental. CPU remains the default.'):'This Moonshine runtime uses CPU; NVIDIA acceleration is not exposed by this engine.'}
    function renderRuntimeChoices(settings){const models=runtimeOptions?.whisper?.models||[];const modelChoices=[['default','Use saved Whisper model'],...models.map(m=>[m.id,whisperLabel(m)])];choices(defaultsForm.elements.whisper_model,modelChoices,settings.whisper_model);choices(find('stt-form').elements.whisper_model,modelChoices,'default');choices(defaultsForm.elements.whisper_device,deviceChoices(),settings.whisper_device);choices(find('stt-form').elements.device,deviceChoices(),'default');choices(defaultsForm.elements.whisper_compute_type,precisionChoices(settings.whisper_device),settings.whisper_compute_type);choices(defaultsForm.elements.tts_device,[['cpu','CPU — normal processor'],['cuda',runtimeOptions?.hardware?.pocket_nvidia_available?'NVIDIA GPU — experimental':'NVIDIA GPU — not available',!runtimeOptions?.hardware?.pocket_nvidia_available]],settings.tts_device);refreshWhisperControls();refreshTtsDevice()}
    const engineFor = model=>model==='edge-tts'?'edge':model==='pocket-tts'?'pocket':'moonshine';
    async function request(path, init={}) {
      if(listener.signal.aborted)throw new DOMException("Session ended","AbortError");
      const {activeTask,...config}=init;
      const method=String(config.method||'GET').toUpperCase();
      const labels={"/settings":"Saving audio defaults","/voices":"Saving private voice","/catalog":"Refreshing voice catalog",
        "/huggingface-access":"Saving Hugging Face access","/unload":"Unloading audio worker","/install":"Starting audio installation"};
      const task=activeTask || (method==='GET'||method==='HEAD'?null:window.TankTasks?.begin(
        labels[path.replace("/api/local-audio","")] || "Updating audio settings",path.includes("/voices")?{page:"workspace",tab:"voices"}:{page:"local-inference",tab:"defaults"}));
      const headers=new Headers(init.headers);
      if(activeTask)headers.set("x-tank-task-id",activeTask.id);
      if(options.csrf)headers.set('x-csrf-token',options.csrf());
      if(init.body && !(init.body instanceof FormData))headers.set('content-type','application/json');
      try {
        const response=await fetch(base+path,{credentials:'same-origin',signal:listener.signal,...config,headers});
        task?.attachRequest(response.headers.get('x-request-id'));
        if(!response.ok){let value;try{value=await response.json()}catch{}const detail=value?.detail||value?.error;throw new Error(typeof detail==='string'?detail:detail?.message||'Audio request failed ('+response.status+')')}
        if(!activeTask)task?.complete('Done');
        return response;
      } catch(error) {
        task?.fail(error.message||'Audio request failed');
        throw error;
      }
    }
    const api=(path='',init={})=>request('/api/local-audio'+path,init);
    const run=fn=>async event=>{
      event?.preventDefault();
      const target=options.current();
      try{await fn(event)}catch(error){report(target,error.message)}
    };
    async function copy(value){try{await navigator.clipboard.writeText(value);notice('Copied.')}catch{window.prompt('Copy this value:',value)}}
    const visibleVoices=model=>[...knownVoices,...edgeVoices].filter(v=>(v.models||[]).includes(model));
    function populate(select,model,selected){select.replaceChildren();visibleVoices(model).forEach(v=>{const option=document.createElement('option');option.value=v.id;option.textContent=v.label+(v.private?' · private · '+v.id.slice(-8):'');select.append(option)});select.value=selected||'';if(!select.value)select.selectedIndex=0}
    function renderCatalog(){
      const model=find('speech-form').elements.model.value, query=find('voice-search').value.toLowerCase();
      const voices=visibleVoices(model).filter(v=>[v.label,v.id,...(v.languages||[])].join(' ').toLowerCase().includes(query));
      find('catalog').innerHTML=voices.slice(0,25).map(v=>`<article class="audio-card"><strong>${esc(v.label)}</strong><span>${esc(modelNames[model])} · ${v.private?'Private clone':'Built-in voice'}</span><code>${esc(v.id)}</code><small>${esc((v.languages||[]).filter(Boolean).join(', '))}</small><div class="inline-actions"><button type="button" data-voice-use="${esc(v.id)}">Use voice</button><button type="button" data-copy-voice="${esc(v.id)}">Copy ID</button></div></article>`).join('')||'<p>No voices loaded for this model.</p>';
      find('catalog-count').textContent=voices.length>25?'Showing 25 of '+voices.length+' voices. Filter by name, ID or language.':voices.length+' voices for '+modelNames[model];
    }
    async function selectModel(){
      const speech=find('speech-form'), model=speech.elements.model.value;
      if(!model)return;
      if(currentSettings?.enabled)report("speech","");
      if(model==='edge-tts'&&!edgeVoices.length){report('speech','Loading Edge TTS voices…');edgeVoices=(await(await request('/edgetts/v1/audio/voices')).json()).data;report('speech',edgeVoices.length+' Edge TTS voices loaded.');if(speech.elements.model.value!==model)return}
      populate(speech.elements.voice,model,selectedVoice||speech.elements.voice.value);selectedVoice='';
      find('voice-help').textContent=model==='edge-tts'?'Edge TTS uses Microsoft’s online speech service; cloned voices are not supported.':'Choose a built-in voice or your private clone. Model weights may download on first use.';
      renderCatalog();
      refreshTtsDevice();
    }
    async function refresh(){
      const value=await(await api()).json();
      if(listener.signal.aborted)return;
      knownVoices=value.voices;
      currentSettings=value.settings;
      options.inventory(value);
      if(!runtimeOptions)runtimeOptions=await(await api('/options')).json();
      if(listener.signal.aborted)return;
      options.inventory({...value,whisper:runtimeOptions.whisper});
      choices(find('speech-form').elements.model,value.models.filter(m=>m.capability==='audio.speech').map(m=>[m.id,(m.label||m.id)+(m.installed?'':' · not installed'),!m.installed]),firstLoad?value.settings.tts_model:undefined);
      choices(find('stt-form').elements.model,value.models.filter(m=>m.capability==='audio.transcribe').map(m=>[m.id,(m.label||m.id)+(m.installed?'':' · not installed'),!m.installed]),firstLoad?value.settings.stt_model:undefined);firstLoad=false;
      renderRuntimeChoices(value.settings);
      for(const name of Object.keys(panels))report(name,"");
      for(const [kind,action] of [["speech","speech-form"],["transcribe","stt-form"]]) {
        const form=find(action);
        const available=value.models.some(row=>row.id===form.elements.model.value && row.installed);
        if(!value.settings.enabled)report(kind,"The administrator has disabled local audio.");
        else if(!available)report(kind,"Choose an installed model or install this engine in Local inference.");
        const submit=form.querySelector("button[type=submit]");
        submit.disabled=readOnly || !available || !value.settings.enabled || Boolean(submit.dataset.busy);
      }
      const form=find('settings');Object.entries(value.settings).forEach(([k,v])=>{const field=form.elements[k];if(field){if(field.type==='checkbox')field.checked=v;else {if(field.tagName==='SELECT'&&![...field.options].some(o=>o.value===String(v))){const option=document.createElement('option');option.value=String(v);option.textContent='Saved choice — '+v;field.append(option)}field.value=v}}});
      if(form.elements.tts_model.value==='edge-tts'&&!edgeVoices.length && value.models.some(m=>m.id==="edge-tts"&&m.installed)){
        try{edgeVoices=(await(await request('/edgetts/v1/audio/voices')).json()).data||[];}
        catch(error){report("settings","Edge voice list unavailable. "+error.message);}
      }
      if(listener.signal.aborted)return;
      populate(form.elements.voice,form.elements.tts_model.value,value.settings.voice);
      find('voices').innerHTML=value.voices.filter(v=>v.private).map(v=>`<article class="audio-card"><strong>${esc(v.label)}</strong><span>Moonshine TTS / Pocket TTS</span><small>Created ${esc(new Date(v.created_at*1000).toLocaleString())}</small><code>${esc(v.id)}</code><audio controls preload="none" src="${esc(base+'/api/local-audio/voices/'+encodeURIComponent(v.id))}"></audio><div class="inline-actions"><button data-copy-voice="${esc(v.id)}">Copy ID</button><button type="button" data-voice-test="${esc(v.id)}">Test voice</button><button data-voice-rename="${esc(v.id)}">Rename</button><button data-voice-delete="${esc(v.id)}">Remove</button></div></article>`).join('')||'<p>No private voices saved.</p>';
      find('removed').innerHTML=(value.removed_voices||[]).map(v=>`<article class="audio-card"><strong>${esc(v.label)}</strong><code>${esc(v.id)}</code><button data-voice-restore="${esc(v.id)}">Restore</button></article>`).join('')||'<p>No removed voices.</p>';
      if(readOnly)voiceRoot.querySelectorAll("[data-voice-rename],[data-voice-delete],[data-voice-restore],[data-voice-test]").forEach(button=>button.hidden=true);
      const access=value.huggingface_access||{};find('hf-status').textContent=access.cloning_error||(access.configured?'Encrypted read token saved. Cloning access is checked when the model loads.':'No read token saved here. Pocket cloning may require account authorization.');
      loaded=true;
      if(options.current()==="speech")await selectModel();
    }
    function ensure(force=false) {
      if(listener.signal.aborted)return Promise.resolve();
      if(pending)return pending;
      if(force)runtimeOptions=null;
      if(loaded && !force)return Promise.resolve();
      for(const name of Object.keys(panels))report(name,"Loading audio settings…");
      pending=refresh().catch(error=>{
        for(const name of Object.keys(panels))report(name,error.message);
        throw error;
      }).finally(()=>pending=null);
      return pending;
    }
    const clickAction=run(async event=>{
      const button=event.target.closest('button');if(!button)return;
      if(button.dataset.copyVoice!==undefined)return copy(button.dataset.copyVoice);
      if(button.dataset.voiceTest){
        const voice=knownVoices.find(item=>item.id===button.dataset.voiceTest);
        const speech=find("speech-form");
        const compatible=(voice?.models || []).filter(model=>model!=="edge-tts");
        const available=(runtimeOptions?.models || []).filter(row=>row.installed && compatible.includes(row.id));
        const model=available.find(row=>row.id===speech.elements.model.value)?.id || available[0]?.id;
        if(!model)throw Error("Install Moonshine TTS or Pocket TTS to test this clone.");
        await options.open("speech", model);
        speech.elements.model.value=model;selectedVoice=voice.id;
        await selectModel();
        await runAudioSample(speech,"speech");
        return;
      }
      if(button.dataset.voiceUse){find('speech-form').elements.voice.value=button.dataset.voiceUse;return}
      const id=button.dataset.voiceRename||button.dataset.voiceDelete||button.dataset.voiceRestore;if(!id)return;
      if(button.dataset.voiceRename){const voice=knownVoices.find(v=>v.id===id);const label=prompt('Rename '+voice.label+' ('+id.slice(-8)+'):',voice.label);if(label===null)return;await api('/voices/'+encodeURIComponent(id),{method:'PATCH',body:JSON.stringify({label})})}
      if(button.dataset.voiceDelete){const voice=knownVoices.find(v=>v.id===id);if(!confirm('Remove '+voice.label+' ('+id.slice(-8)+') from your account and clients? You can restore it below.'))return;await api('/voices/'+encodeURIComponent(id),{method:'DELETE'})}
      if(button.dataset.voiceRestore)await api('/voices/'+encodeURIComponent(id)+'/restore',{method:'POST'});
      await refresh();
    });
    for(const root of roots)root.addEventListener("click", event=>{
      if(event.target.closest("[data-copy-voice],[data-voice-use],[data-voice-test],[data-voice-rename],[data-voice-delete],[data-voice-restore]"))clickAction(event);
    },{signal:listener.signal});
    find("voice-search").oninput=renderCatalog;
    find('speech-form').elements.model.onchange=run(selectModel);
    find('stt-form').elements.model.onchange=refreshWhisperControls;
    find('stt-form').elements.device.onchange=refreshWhisperControls;
    find('settings').elements.whisper_device.onchange=()=>choices(find('settings').elements.whisper_compute_type,precisionChoices(find('settings').elements.whisper_device.value));
    find('settings').elements.tts_model.onchange=run(async()=>{const model=find('settings').elements.tts_model.value;if(model==='edge-tts'&&!edgeVoices.length)edgeVoices=(await(await request('/edgetts/v1/audio/voices')).json()).data;populate(find('settings').elements.voice,model)});
    find('settings').onsubmit=run(async e=>{const values={};[...e.target.elements].filter(f=>f.name).forEach(f=>values[f.name]=f.type==='checkbox'?f.checked:numericSettings.has(f.name)?Number(f.value):f.value);await api('/settings',{method:'PUT',body:JSON.stringify(values)});await refresh();notice('Administrator audio defaults saved.')});
    find('hf-form').onsubmit=run(async e=>{const token=e.target.elements.token.value;if(!token&&!confirm('Remove the saved Hugging Face token?'))return;await api('/huggingface-access',{method:'PUT',body:JSON.stringify({token})});e.target.reset();await refresh();notice('Hugging Face access saved.')});
    find('unload').onclick=run(async()=>{await api('/unload',{method:'POST'});await refresh()});
    find('discover').onclick=run(async()=>{notice('Discovering voices…');await api('/catalog',{method:'POST'});edgeVoices=[];await refresh()});
    find('voice-form').onsubmit=run(async e=>{const data=new FormData(e.target);data.set('consent','true');const voice=await(await api('/voices',{method:'POST',body:data})).json();selectedVoice=voice.id;if(find('speech-form').elements.model.value==='edge-tts')find('speech-form').elements.model.value='moonshine-tts';await refresh();notice('Private voice saved. Its reference is encrypted; test it using a compatible speech model.')});
    async function fetchSpeechResult(body,task) {
      const start=await api("/speech/jobs",{method:"POST",body,activeTask:task});
      const {job_id:id}=await start.json();
      const path="/speech/jobs/"+encodeURIComponent(id);
      for(;;) {
        const status=await(await api(path)).json();
        task?.attachRequest(status.request_id);
        if(status.state==="failed")throw Error(status.error||"Speech generation failed.");
        if(status.state==="complete")return {response:await api(path+"?download=true"),job:id};
        task?.progress("Generating speech…");
        await new Promise(resolve=>setTimeout(resolve,1800));
      }
    }

    async function runAudioSample(form,kind) {
      const button=form.querySelector('button[type="submit"],button');
      if(button.dataset.busy)return;
      button.dataset.busy="true";button.disabled=true;
      const speech=kind==="speech",label=speech?"Generating speech":"Transcribing audio";
      const task=window.TankTasks?.begin(label,{page:"playground",tab:kind});
      report(kind,label+"…");
      const shouldSave=form.querySelector("[data-save-sample]").checked;
      const model=form.elements.model.value;
      const sampleLabel=speech ? (form.elements.voice.selectedOptions[0]?.textContent || model)+" · Speech" : model+" · Transcript";
      task?.progress(speech?"Submitting text and selected voice":"Uploading the audio sample");
      try {
        const body=speech?JSON.stringify({...Object.fromEntries(new FormData(form)),response_format:"wav"}):new FormData(form);
        const {response,job}=speech ? await fetchSpeechResult(body,task) :
          {response:await api("/transcribe",{method:"POST",body,activeTask:task})};
        if(listener.signal.aborted)return;
        const requestId=response.headers.get("x-request-id");
        task?.attachRequest(requestId);
        let transcript;
        const target=find(speech?"speech-result":"transcript");
        if(speech) {
          const blob=await response.blob();
          if(listener.signal.aborted)return;
          if(target._url)URL.revokeObjectURL(target._url);
          target._url=URL.createObjectURL(blob);
          target.replaceChildren(TankMedia.element(target._url,blob.type||"audio/wav"));
        } else {
          const result=await response.json();
          if(listener.signal.aborted)return;
          transcript=result.text || "";
          const text=document.createElement("p");
          text.textContent=transcript || "No speech detected.";
          target.replaceChildren(text);
        }
        void TankMedia.acknowledge(response,base);
        const message=speech?"Speech is ready to play.":"Transcription complete.";
        report(kind,message);
        if(speech || transcript) {
          const save=options.saveButton({job,transcript,model,requestId,label:sampleLabel});
          target.append(save);
          if(shouldSave){
            task?.progress("Saving in Workspace…");
            if(!await save.onclick())throw Error("The sample finished, but saving failed. Use Save again while the preview is open.");
          }
        }
        task?.complete(message);
      } catch(error) {
        task?.fail(error.message);report(kind,error.message);
      } finally {
        delete button.dataset.busy;button.disabled=readOnly || !currentSettings?.enabled;
      }
    }
    find('speech-form').onsubmit=run(event=>runAudioSample(event.currentTarget,"speech"));
    find('stt-form').onsubmit=run(event=>runAudioSample(event.currentTarget,"transcribe"));
    return {
      ensure,
      async show(name,model) {
        await ensure();
        if(listener.signal.aborted)return;
        const speech=find("speech-form");
        if(name==="speech") {
          if(model)speech.elements.model.value=model;
          await selectModel();
        }
        if(name==="transcribe" && model){
          find("stt-form").elements.model.value=model;
          refreshWhisperControls();
        }
      },
      destroy(){
        listener.abort();
        const url=find("speech-result")?._url;
        if(url)URL.revokeObjectURL(url);
        roots.forEach(root=>root.replaceChildren());
      }
    };
  }
};
