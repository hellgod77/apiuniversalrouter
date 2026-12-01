/* v15.44-audio-observability-streaming: plain-language local audio UI. */
window.TankAudio = {
  mount(container, options={}) {
    if (!container) return;
    const base = options.basePath || window.TANK_PUBLIC_BASE || window.TANK_CONFIG?.basePath || '';
    const esc = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
    const modelNames = {'moonshine-en':'Moonshine STT','moonshine-tts':'Moonshine TTS','pocket-tts':'Pocket TTS','edge-tts':'OpenAI Edge TTS','faster-whisper':'Faster Whisper'};
    if (!document.getElementById('audio-panel-style')) {
      const link=document.createElement('link');link.id='audio-panel-style';link.rel='stylesheet';link.href=new URL('local-audio.css?build=15.6.3-r5.20.10',document.querySelector('script[src*="local-audio.js"]').src).href;document.head.append(link);
    }
    container.classList.add('audio-panel');
    container.innerHTML=`
      <div class="sectionhead audio-section-head"><div><p class="eyebrow">SPEECH · TRANSCRIPTION · VOICES</p><h1>Local audio</h1></div><button data-audio="refresh">Refresh</button></div>
      <p>Use your router account API key. Client URLs below use this router's hostname—not localhost or engine ports.</p>
      <div class="notice" role="status" data-audio="status">Loading audio settings…</div><label class="checkline"><input data-audio="enabled-toggle" type="checkbox" disabled> Enable all built-in speech and transcription</label><div data-audio="engine-status" class="audio-cards"></div>
      <div class="inline-actions audio-install-actions" aria-label="Install local audio engines">
        <button type="button" data-audio="install">Install Moonshine STT/TTS</button>
        <button type="button" data-audio="pocket">Install Pocket TTS</button>
        <button type="button" data-audio="install-log">View installation log</button>
      </div>
      <nav class="audio-tabs" aria-label="Audio sections">
        <button data-audio-tab="speech" aria-selected="true">Text to speech</button><button data-audio-tab="transcribe">Speech to text</button>
        <button data-audio-tab="voices">My voices</button><button data-audio-tab="connections">Client connections</button><button data-audio-tab="settings">Engine settings</button>
      </nav>
      <section data-audio-panel="speech">
        <h2>Generate speech</h2><form data-audio="speech-form" class="form-grid">
          <label>Speech model<select name="model"><option value="moonshine-tts">Moonshine TTS</option><option value="pocket-tts">Pocket TTS</option><option value="edge-tts">OpenAI Edge TTS</option></select></label>
          <label>Voice for this model<select name="voice"></select></label>
          <label>Run speech on<select name="device"><option value="default">Use saved speech processor</option></select></label>
          <label class="wide">Text<textarea name="input" rows="4" required>Hello, this is a voice preview from the model router.</textarea></label>
          <button>Generate preview</button>
        </form><p data-audio="voice-help" class="muted"></p><p data-audio="tts-device-help"></p><div data-audio="speech-result"></div>
        <h2>Available voices</h2><label>Filter voices<input data-audio="voice-search" type="search" placeholder="Name, language or voice ID"></label><div data-audio="catalog" class="audio-cards"></div><p data-audio="catalog-count" class="muted"></p>
      </section>
      <section data-audio-panel="transcribe" hidden>
        <h2>Transcribe a recording</h2><form data-audio="stt-form" class="form-grid">
          <label>Recognition model<select name="model"><option value="moonshine-en">Moonshine STT</option><option value="faster-whisper">Faster Whisper</option></select></label>
          <label data-whisper-control>Whisper size / version<select name="whisper_model"></select></label>
          <label data-whisper-control>Run recognition on<select name="device"></select></label>
          <label data-whisper-control>Memory / precision<select name="compute_type"></select></label>
          <label>Recording<input name="file" type="file" accept="audio/*" required></label><button>Transcribe</button>
        </form><p data-audio="whisper-help"></p><div data-audio="transcript"></div>
      </section>
      <section data-audio-panel="voices" hidden>
        <h2>My cloned voices</h2><p>Names identify voices in the interface. Clients must send the unique voice ID. Cloned voices work with Moonshine or Pocket TTS, not Edge TTS.</p>
        <div data-audio="voices" class="audio-cards"></div>
        <details><summary>Add a private voice</summary><form data-audio="voice-form" class="form-grid">
          <label>Unique voice name<input name="label" required maxlength="80" placeholder="My narration voice"></label>
          <label>Clean recording, 2–30 seconds<input name="file" type="file" accept="audio/*" required></label>
          <label class="wide">Words spoken in the sample (optional)<textarea name="reference_text" rows="2"></textarea></label>
          <label class="wide"><input name="consent" type="checkbox" required> This is my voice, or I have permission to clone it.</label><button>Save private voice</button>
        </form></details>
        <details><summary>Removed voices · restore if needed</summary><p>Removed voices disappear from clients and cannot be used. Their encrypted reference recordings remain available here for recovery.</p><div data-audio="removed" class="audio-cards"></div></details>
      </section>
      <section data-audio-panel="connections" hidden>
        <h2>Connect a client</h2><p>Paste the API base URL, your router account key, and the model ID. The client appends <code>/audio/speech</code> or <code>/audio/transcriptions</code>.</p>
        <div data-audio="models" class="audio-cards"></div>
        <p>Voice discovery: <code data-audio="voice-url"></code>. It returns only built-in voices and voices owned by the authenticated account. Add <code>?model=pocket-tts</code> to filter.</p>
        <p>Some clients, including Nextcloud's OpenAI integration, use a manually configured voice list. Copy the voice ID from My voices into that client's voice setting; publishing a catalog cannot force the client to read it.</p>
      </section>
      <section data-audio-panel="settings" hidden>
        <h2>Engine defaults</h2><form data-audio="settings" class="form-grid">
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
        <div class="inline-actions"><button data-audio="unload">Unload engines</button><button data-audio="discover">Refresh voice catalog</button></div>
        <h2>Pocket TTS cloning access</h2><p>Built-in voices and cloning weights are separate. First <a href="https://huggingface.co/kyutai/pocket-tts" target="_blank" rel="noopener">accept the model's terms on Hugging Face</a>. Then save a read token belonging to that account. The token is encrypted and never shown to clients.</p>
        <p data-audio="hf-status"></p><form data-audio="hf-form" class="form-grid"><label>Hugging Face read token<input type="password" name="token" autocomplete="new-password" placeholder="hf_…"></label><button>Save access · administrator</button></form>
        <details><summary>Technical details · optional JSON</summary><div data-audio="debug"></div></details>
      </section>`;
    const find = name => container.querySelector('[data-audio="'+name+'"]');
    let knownVoices=[], edgeVoices=[], refreshTimer, selectedVoice='', runtimeOptions=null, currentSettings=null, firstLoad=true;
    const numericSettings=new Set(['threads','max_upload_mb','max_audio_seconds','max_text_chars','worker_timeout_seconds']);
    function choices(field,items,selected){const previous=selected??field.value;field.replaceChildren();items.forEach(([value,label,disabled])=>{const option=document.createElement('option');option.value=String(value);option.textContent=label;option.disabled=Boolean(disabled);field.append(option)});field.value=String(previous);if(!field.value)field.selectedIndex=0}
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
    function refreshWhisperControls(){const form=find('stt-form'),enabled=form.elements.model.value==='faster-whisper';container.querySelectorAll('[data-whisper-control]').forEach(label=>{label.hidden=!enabled;label.querySelector('select').disabled=!enabled});choices(form.elements.compute_type,precisionChoices(form.elements.device.value));find('whisper-help').textContent=!enabled?'Moonshine uses CPU in this bundled runtime.':runtimeOptions?.whisper?.error||'Choose a Whisper model. Models marked “downloads on first use” are not installed yet; running them starts that download. NVIDIA appears only when this Whisper runtime detects it.'}
    function refreshTtsDevice(){const form=find('speech-form'),pocket=form.elements.model.value==='pocket-tts',available=Boolean(runtimeOptions?.hardware?.pocket_nvidia_available);choices(form.elements.device,[['default','Use saved speech processor'],['cpu','CPU — normal processor'],['cuda',available?'NVIDIA GPU — experimental':'NVIDIA GPU — not available',!available]]);form.elements.device.disabled=!pocket;find('tts-device-help').textContent=form.elements.model.value==='edge-tts'?'Online speech — your local CPU/GPU is not used.':pocket?'Pocket NVIDIA mode is experimental and requires compatible GPU-enabled PyTorch. CPU remains the default.':'This Moonshine runtime uses CPU; NVIDIA acceleration is not exposed by this engine.'}
    function renderRuntimeChoices(settings){const models=runtimeOptions?.whisper?.models||[];const modelChoices=[['default','Use saved Whisper model'],...models.map(m=>[m.id,whisperLabel(m)])];choices(defaultsForm.elements.whisper_model,modelChoices,settings.whisper_model);choices(find('stt-form').elements.whisper_model,modelChoices,'default');choices(defaultsForm.elements.whisper_device,deviceChoices(),settings.whisper_device);choices(find('stt-form').elements.device,deviceChoices(),'default');choices(defaultsForm.elements.whisper_compute_type,precisionChoices(settings.whisper_device),settings.whisper_compute_type);choices(defaultsForm.elements.tts_device,[['cpu','CPU — normal processor'],['cuda',runtimeOptions?.hardware?.pocket_nvidia_available?'NVIDIA GPU — experimental':'NVIDIA GPU — not available',!runtimeOptions?.hardware?.pocket_nvidia_available]],settings.tts_device);refreshWhisperControls();refreshTtsDevice()}
    const notice=message=>find('status').textContent=message;
    const engineFor = model=>model==='edge-tts'?'edge':model==='pocket-tts'?'pocket':'moonshine';
    async function request(path, init={}) {
      const method=String(init.method||'GET').toUpperCase();
      const task=method==='GET'||method==='HEAD'?null:window.TankTasks?.begin('Audio setting', {page:'local-inference'});
      const headers=new Headers(init.headers);
      if(options.csrf)headers.set('x-csrf-token',options.csrf());
      if(init.body && !(init.body instanceof FormData))headers.set('content-type','application/json');
      try {
        const response=await fetch(base+path,{credentials:'same-origin',...init,headers});
        if(!response.ok){let value;try{value=await response.json()}catch{}const detail=value?.detail||value?.error;throw new Error(typeof detail==='string'?detail:detail?.message||'Audio request failed ('+response.status+')')}
        task?.complete('Done');
        return response;
      } catch(error) {
        task?.fail(error.message||'Audio request failed');
        throw error;
      }
    }
    const api=(path='',init={})=>request('/api/local-audio'+path,init);
    const run=fn=>async event=>{event?.preventDefault();try{await fn(event)}catch(error){notice(error.message)}};
    async function copy(value){try{await navigator.clipboard.writeText(value);notice('Copied.')}catch{window.prompt('Copy this value:',value)}}
    const visibleVoices=model=>[...knownVoices,...edgeVoices].filter(v=>(v.models||[]).includes(model));
    function populate(select,model,selected){select.replaceChildren();visibleVoices(model).forEach(v=>{const option=document.createElement('option');option.value=v.id;option.textContent=v.label+(v.private?' · private · '+v.id.slice(-8):'');select.append(option)});select.value=selected||'';if(!select.value)select.selectedIndex=0}
    function renderCatalog(){
      const model=find('speech-form').elements.model.value, query=find('voice-search').value.toLowerCase();
      const voices=visibleVoices(model).filter(v=>[v.label,v.id,...(v.languages||[])].join(' ').toLowerCase().includes(query));
      find('catalog').innerHTML=voices.slice(0,25).map(v=>`<article class="audio-card"><strong>${esc(v.label)}</strong><span>${esc(modelNames[model])} · ${v.private?'Private clone':'Built-in voice'}</span><code>${esc(v.id)}</code><small>${esc((v.languages||[]).filter(Boolean).join(', '))}</small><div class="inline-actions"><button type="button" data-voice-use="${esc(v.id)}">Use voice</button><button type="button" data-copy="${esc(v.id)}">Copy ID</button></div></article>`).join('')||'<p>No voices loaded for this model.</p>';
      find('catalog-count').textContent=voices.length>25?'Showing 25 of '+voices.length+' voices. Filter by name, ID or language.':voices.length+' voices for '+modelNames[model];
    }
    async function selectModel(){
      const speech=find('speech-form'), model=speech.elements.model.value;
      if(model==='edge-tts'&&!edgeVoices.length){notice('Loading Edge TTS voices…');edgeVoices=(await(await request('/edgetts/v1/audio/voices')).json()).data;notice(edgeVoices.length+' Edge TTS voices loaded.');if(speech.elements.model.value!==model)return}
      populate(speech.elements.voice,model,selectedVoice||speech.elements.voice.value);selectedVoice='';
      find('voice-help').textContent=model==='edge-tts'?'Edge TTS uses Microsoft’s online speech service; cloned voices are not supported.':'Choose a built-in voice or your private clone. Model weights may download on first use.';
      renderCatalog();
      refreshTtsDevice();
    }
    async function refresh(){
      const value=await(await api()).json();knownVoices=value.voices;currentSettings=value.settings;
      find('enabled-toggle').checked=Boolean(value.settings.enabled);find('enabled-toggle').disabled=!options.isAdmin?.();
      find('engine-status').innerHTML=value.models.map(m=>`<article class="audio-card"><strong>${esc(m.label||m.id)}</strong><span>${!value.settings.enabled?'Disabled':m.installed?'Installed · ready to load':'Not installed'}</span>${m.service_status?'<small>Service: '+esc(m.service_status)+'</small>':''}</article>`).join('');
      if(!runtimeOptions)runtimeOptions=await(await api('/options')).json();
      choices(find('speech-form').elements.model,value.models.filter(m=>m.capability==='audio.speech').map(m=>[m.id,(m.label||m.id)+(m.installed?'':' · not installed')]),firstLoad?value.settings.tts_model:undefined);
      choices(find('stt-form').elements.model,value.models.filter(m=>m.capability==='audio.transcribe').map(m=>[m.id,(m.label||m.id)+(m.installed?'':' · not installed')]),firstLoad?value.settings.stt_model:undefined);firstLoad=false;
      renderRuntimeChoices(value.settings);
      notice(!value.settings.enabled?'Audio is DISABLED. Enable it above to generate speech or transcribe.':value.installing?'Installing — see the task bar for progress.':value.install_error||'Audio enabled. Select an installed engine below; models load when used.');
      const form=find('settings');Object.entries(value.settings).forEach(([k,v])=>{const field=form.elements[k];if(field){if(field.type==='checkbox')field.checked=v;else {if(field.tagName==='SELECT'&&![...field.options].some(o=>o.value===String(v))){const option=document.createElement('option');option.value=String(v);option.textContent='Saved choice — '+v;field.append(option)}field.value=v}}});
      if(form.elements.tts_model.value==='edge-tts'&&!edgeVoices.length){try{edgeVoices=(await(await request('/edgetts/v1/audio/voices')).json()).data}catch{}}
      populate(form.elements.voice,form.elements.tts_model.value,value.settings.voice);
      find('voices').innerHTML=value.voices.filter(v=>v.private).map(v=>`<article class="audio-card"><strong>${esc(v.label)}</strong><span>Moonshine TTS / Pocket TTS</span><small>Created ${esc(new Date(v.created_at*1000).toLocaleString())}</small><code>${esc(v.id)}</code><audio controls preload="none" src="${esc(base+'/api/local-audio/voices/'+encodeURIComponent(v.id))}"></audio><div class="inline-actions"><button data-copy="${esc(v.id)}">Copy ID</button><button data-voice-rename="${esc(v.id)}">Rename</button><button data-voice-delete="${esc(v.id)}">Remove</button></div></article>`).join('')||'<p>No private voices saved.</p>';
      find('removed').innerHTML=(value.removed_voices||[]).map(v=>`<article class="audio-card"><strong>${esc(v.label)}</strong><code>${esc(v.id)}</code><button data-voice-restore="${esc(v.id)}">Restore</button></article>`).join('')||'<p>No removed voices.</p>';
      find('models').innerHTML=value.models.map(m=>{const url=location.origin+base+m.api_base_path;return `<article class="audio-card"><strong>${esc(m.label||modelNames[m.id]||m.id)}</strong><span>${m.capability==='audio.speech'?'Text to speech':'Speech to text'} · ${m.ready===null?'Engine connection · checked on use':m.ready?'Installed / service online':'Runtime or service required'}</span><label>API base URL<code>${esc(url)}</code></label><label>Model ID<code>${esc(m.id)}</code></label><div class="inline-actions"><button data-copy="${esc(url)}">Copy URL</button><button data-copy="${esc(m.id)}">Copy model</button></div></article>`}).join('');
      find('voice-url').textContent=location.origin+base+'/v1/audio/voices';
      const access=value.huggingface_access||{};find('hf-status').textContent=access.cloning_error||(access.configured?'Encrypted read token saved. Cloning access is checked when the model loads.':'No read token saved here. Pocket cloning may require account authorization.');
      find('debug').replaceChildren(TankMedia.section('Audio runtime details',value));await selectModel();
      find('speech-form').querySelector('button').disabled=!value.settings.enabled;find('stt-form').querySelector('button').disabled=!value.settings.enabled;
      clearTimeout(refreshTimer);if(value.installing)refreshTimer=setTimeout(()=>run(refresh)(),3000);
    }
    const clickAction=run(async event=>{
      const tab=event.target.closest('[data-audio-tab]');if(tab){container.querySelectorAll('[data-audio-panel]').forEach(el=>el.hidden=el.dataset.audioPanel!==tab.dataset.audioTab);container.querySelectorAll('[data-audio-tab]').forEach(el=>el.setAttribute('aria-selected',String(el===tab)));return}
      const button=event.target.closest('button');if(!button)return;
      if(button.dataset.copy!==undefined)return copy(button.dataset.copy);
      if(button.dataset.voiceUse){find('speech-form').elements.voice.value=button.dataset.voiceUse;return}
      const id=button.dataset.voiceRename||button.dataset.voiceDelete||button.dataset.voiceRestore;if(!id)return;
      if(button.dataset.voiceRename){const voice=knownVoices.find(v=>v.id===id);const label=prompt('Rename '+voice.label+' ('+id.slice(-8)+'):',voice.label);if(label===null)return;await api('/voices/'+encodeURIComponent(id),{method:'PATCH',body:JSON.stringify({label})})}
      if(button.dataset.voiceDelete){const voice=knownVoices.find(v=>v.id===id);if(!confirm('Remove '+voice.label+' ('+id.slice(-8)+') from your account and clients? You can restore it below.'))return;await api('/voices/'+encodeURIComponent(id),{method:'DELETE'})}
      if(button.dataset.voiceRestore)await api('/voices/'+encodeURIComponent(id)+'/restore',{method:'POST'});
      await refresh();
    });
    container.addEventListener('click',event=>{if(event.target.closest('[data-audio-tab],[data-copy],[data-voice-use],[data-voice-rename],[data-voice-delete],[data-voice-restore]'))clickAction(event)});
    find('enabled-toggle').onchange=run(async e=>{const enabled=e.target.checked;await api('/settings',{method:'PUT',body:JSON.stringify({...currentSettings,enabled})});await refresh();notice(enabled?'Audio enabled.':'Audio disabled.');});
    find('refresh').onclick=run(async()=>{runtimeOptions=null;await refresh()});find('voice-search').oninput=renderCatalog;
    find('speech-form').elements.model.onchange=run(selectModel);
    find('stt-form').elements.model.onchange=refreshWhisperControls;
    find('stt-form').elements.device.onchange=refreshWhisperControls;
    find('settings').elements.whisper_device.onchange=()=>choices(find('settings').elements.whisper_compute_type,precisionChoices(find('settings').elements.whisper_device.value));
    find('settings').elements.tts_model.onchange=run(async()=>{const model=find('settings').elements.tts_model.value;if(model==='edge-tts'&&!edgeVoices.length)edgeVoices=(await(await request('/edgetts/v1/audio/voices')).json()).data;populate(find('settings').elements.voice,model)});
    find('settings').onsubmit=run(async e=>{const values={};[...e.target.elements].filter(f=>f.name).forEach(f=>values[f.name]=f.type==='checkbox'?f.checked:numericSettings.has(f.name)?Number(f.value):f.value);await api('/settings',{method:'PUT',body:JSON.stringify(values)});await refresh();notice('Administrator audio defaults saved.')});
    find('hf-form').onsubmit=run(async e=>{const token=e.target.elements.token.value;if(!token&&!confirm('Remove the saved Hugging Face token?'))return;await api('/huggingface-access',{method:'PUT',body:JSON.stringify({token})});e.target.reset();await refresh();notice('Hugging Face access saved.')});
    async function monitorInstall(task){
      const started=Date.now();
      while(Date.now()-started<45*60*1000){
        await new Promise(resolve=>setTimeout(resolve,2500));
        const value=await(await api()).json();
        if(!value.installing){
          if(value.install_error){task.fail(value.install_error);notice(value.install_error)}
          else task.complete('Installed');
          await refresh();
          return;
        }
        const log=await(await api('/install-log')).json();task?.progress(log.text?.slice(-3500)||'Installing packages…');
      }
      task.fail('Install is still running; check the installation log.');
      notice('Install is still running; check the installation log.');
    }
    ['install','pocket'].forEach(name=>find(name).onclick=run(async()=>{
      if(!confirm('Download '+(name==='pocket'?'Pocket TTS and CPU PyTorch':'Moonshine')+' packages? Models may download separately on first use.'))return;
      const task=window.TankTasks?.begin(name==='pocket'?'Installing Pocket TTS':'Installing Moonshine', {page:'local-inference'});
      await api('/install',{method:'POST',body:JSON.stringify({pocket:name==='pocket'})});
      notice('Installing — the router remains available. You can move to another page.');
      monitorInstall(task).catch(error=>{task?.fail(error.message);notice(error.message)});
      await refresh();
    }));
    find('unload').onclick=run(async()=>{await api('/unload',{method:'POST'});await refresh()});
    find('discover').onclick=run(async()=>{notice('Discovering voices…');await api('/catalog',{method:'POST'});edgeVoices=[];await refresh()});
    find('install-log').onclick=run(async()=>{const value=await(await api('/install-log')).json();find('debug').replaceChildren(TankMedia.section('Installation log',value.text));find('debug').parentElement.open=true});
    find('voice-form').onsubmit=run(async e=>{const data=new FormData(e.target);data.set('consent','true');const voice=await(await api('/voices',{method:'POST',body:data})).json();selectedVoice=voice.id;if(find('speech-form').elements.model.value==='edge-tts')find('speech-form').elements.model.value='moonshine-tts';await refresh();notice('Private voice saved. Its reference is encrypted; test it using a compatible speech model.')});
    find('speech-form').onsubmit=run(async e=>{const body=Object.fromEntries(new FormData(e.target));body.response_format='wav';notice('Generating speech. The first run may download model weights.');const response=await api('/speech',{method:'POST',body:JSON.stringify(body)});const blob=await response.blob();await TankMedia.acknowledge(response,base);const target=find('speech-result');if(target._url)URL.revokeObjectURL(target._url);target._url=URL.createObjectURL(blob);target.replaceChildren(TankMedia.element(target._url,'audio/wav'));notice('Speech received by this browser.')});
    find('stt-form').onsubmit=run(async e=>{notice('Transcribing…');const response=await api('/transcribe',{method:'POST',body:new FormData(e.target)});const result=await response.json();await TankMedia.acknowledge(response,base);find('transcript').replaceChildren(TankMedia.section('Transcript',result.text||result));notice('Transcription received.')});
    document.addEventListener('click',event=>{if(event.target.matches('[data-tab="audio"],[data-page="audio"]'))run(refresh)()});
    run(refresh)();
  }
};
