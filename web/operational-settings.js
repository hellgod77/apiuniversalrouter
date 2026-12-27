window.TankSettings = {
  mount(container, api, path) {
    const heading = document.createElement("h2"); heading.textContent = "Delivery, output, and prompt settings";
    const load = document.createElement("button"); load.type = "button"; load.textContent = "Refresh settings";
    const {preview,button:action}=window.TankImageSettings;
    const body = document.createElement("div"); const message = document.createElement("p"); message.setAttribute("role", "status");
    container.append(heading, load, body, message);
    let generation = 0;
    window.TankSettings.clear = () => {
      generation++;
      load.disabled=false;
      body.replaceChildren();
      message.textContent="";
    };
    document.querySelector('#page-admin [data-panel="runtime"]').addEventListener("click",()=>{
      if(!body.childElementCount && !load.disabled)load.click();
    });
    load.onclick = async () => {
      const current=++generation;
      load.disabled=true;
      message.textContent="Loading settings…";
      try {
        const data = await api(path);
        if(current!==generation)return;
        message.textContent="";
        body.replaceChildren();
        const nav = document.createElement("nav"); nav.className = "secondarynav"; body.append(nav);
        const visibleSettings = Object.entries(data.schema)
          .filter(([key,spec])=>spec.group!=="Image processing" && !["imb_output_fit","imb_upscale_endpoint"].includes(key));
        const groups = [...new Set(visibleSettings.map(([,spec])=>spec.group))];
        const form = document.createElement("form"); form.className = "editorform form-grid"; body.append(form);
        let activeGroup=groups[0];
        let currentFailure="";
        const collect = (group="") => Object.fromEntries(visibleSettings
          .filter(([,spec])=>!group || spec.group===group)
          .map(([name,spec])=>[name,spec.type==="boolean"?form.elements[name].checked:
            spec.type==="number"?Number(form.elements[name].value):form.elements[name].value]));
        const verify = async (group,profile=null,testEndpoint=false,output=null) => {
          const task=window.TankTasks?.begin("Test "+group,{page:"admin"});
          message.textContent="Testing "+group+"…";currentFailure="";
          try {
            const result=await api(path+"/test",{method:"POST",body:{group,values:collect(group),profile,test_endpoint:testEndpoint}});
            const detail=[result.message,result.aspect_ratio ? "Aspect "+result.aspect_ratio:""].filter(Boolean).join(" ");
            message.textContent=detail;task?.complete(detail);
            if(output)preview(result.preview,output);
            return true;
          } catch(error){
            currentFailure=error.message;message.textContent="Test failed. "+error.message;task?.fail(error.message);
            return false;
          }
        };
        groups.forEach((group, index) => {
          const button = document.createElement("button"); button.type = "button"; button.textContent = group; nav.append(button);
          const panel = document.createElement("fieldset"); panel.className = "settings-group"; panel.style.minWidth = "0"; panel.style.border = "0"; panel.style.gridColumn = "1 / -1"; panel.hidden = index !== 0; form.append(panel);
          button.dataset.settingsGroup=group;
          panel.dataset.settingsPanel=group;
          button.setAttribute("aria-pressed",String(index===0));
          button.onclick = () => {
            activeGroup=group;currentFailure="";
            form.querySelectorAll(".settings-group").forEach(item=>item.hidden=item!==panel);
            nav.querySelectorAll("button").forEach(item=>item.setAttribute("aria-pressed",String(item===button)));
          };
          visibleSettings.filter(([, spec]) => spec.group === group).forEach(([name, spec]) => {
            const label = document.createElement("label"); label.textContent = spec.label; label.style.display = "block";
            let input;
            if (["prompt_extraction_variables","prompt_extraction_rules"].includes(name)) { input=document.createElement("input"); input.type="hidden"; }
            else if (spec.type === "textarea") { input = document.createElement("textarea"); input.rows = name === "prompt_rewrite_instruction" ? 8 : 4; input.spellcheck = false; input.className = "wide-textarea"; }
            else if (spec.type === "select") {
              input = document.createElement("select");
              (spec.choices || []).forEach((value) => { const option = document.createElement("option"); option.value = value; option.textContent = ({passthrough:"Passthrough — preserve original bytes",auto:"Automatic — use format preference order",both:"Dual: OpenAI base64 + image link",quad:"Quad compatibility aliases (larger response)",base64:"Base64 image only",url:"Image link only",provider:"Provider's original response",base64_first:"Base64 first",url_first:"Link first"})[value] || value.toUpperCase(); input.append(option); });
            } else { input = document.createElement("input"); input.type = spec.type === "boolean" ? "checkbox" : spec.type; }
            if(name==="return_format_order") {
              const hidden=document.createElement("input");hidden.type="hidden";hidden.name=name;
              const wrapper=document.createElement("div");wrapper.className="settings-control-grid";
              const choices={"":"Unused",png:"PNG",webp:"WebP",jpeg:"JPEG"};
              const order=String(data.values[name] || "").split(",");
              const slots=[0,1,2].map(i=>select(choices,order[i] || ""));
              const sync=()=>{hidden.value=slots.map(slot=>slot.value).filter(Boolean).join(",");};
              slots.forEach((slot,i)=>{field(wrapper,["First format","Second format","Third format"][i],slot);slot.onchange=sync;});
              sync();panel.append(hidden,wrapper);return;
            }
            input.name = name;
            if (spec.type === "boolean") input.checked = Boolean(data.values[name]); else input.value = data.values[name] ?? "";
            if (spec.min !== undefined) { input.min = spec.min; input.max = spec.max; input.step = name === "poll_interval_seconds" ? "0.25" : "1"; }
            label.append(input); panel.append(label);
            if(name==='prompt_extraction_variables'){
              label.firstChild.textContent='Preloaded extraction fields';const box=document.createElement('div');box.className='rule-fields';label.append(box);
              const names={aspect_ratio:'Aspect ratio: --ar and natural orientation',megapixels:'Megapixels: --mp',resolution:'Resolution: --res / --size',match:'Source matching: --match',imb:'Metadata controls: --imb',metadata:'Metadata tags',exif:'EXIF controls'};
              const render=()=>{let selected=[];try{selected=JSON.parse(input.value);}catch{}box.replaceChildren();for(const [field,title] of Object.entries(names)){const l=document.createElement('label');l.className='checkline';const c=document.createElement('input');c.type='checkbox';c.checked=selected.includes(field);c.onchange=()=>{input.value=JSON.stringify([...box.querySelectorAll('input:checked')].map(e=>e.dataset.field));};c.dataset.field=field;l.append(c,document.createTextNode(title));box.append(l);}};input.addEventListener('change',render);render();
            }
            if(name==='prompt_extraction_rules'){
              label.firstChild.textContent='Command / regular-expression mappings';const editor=document.createElement('div');editor.className='rule-editor';label.append(editor);
              let rows=[];const sync=()=>{input.value=JSON.stringify(rows);};
              const render=()=>{editor.replaceChildren();const hint=document.createElement('p');hint.className='formhint';hint.textContent='Keep the preloaded rules above. Add a command on the left and select its provider parameter on the right. Regex uses capture group 1, or enter a fixed value. Explicit --{...} fields take priority.';editor.append(hint);
                rows.forEach((row,index)=>{const card=document.createElement('fieldset');card.className='rule-card';const legend=document.createElement('legend');legend.textContent=row.name||'Mapping '+(index+1);card.append(legend);
                  const field=(name,title,choices)=>{const l=document.createElement('label');l.textContent=title;const el=document.createElement(choices?'select':'input');if(choices){for(const [v,t] of choices){const o=document.createElement('option');o.value=v;o.textContent=t;el.append(o);}}el.value=row[name]??'';el.onchange=()=>{row[name]=el.value;sync();};l.append(el);card.append(l);return el;};
                  field('name','Rule name');field('mode','Match using',[['command','Command (for example --ratio)'],['regex','Regular expression']]);field('pattern','Command or regex pattern');field('target','Maps to parameter',[...['aspect_ratio','size','width','height','resolution','output_megapixels','output_format','seed','guidance_scale','num_inference_steps'].map(x=>[x,x]),...(row.target&&!['aspect_ratio','size','width','height','resolution','output_megapixels','output_format','seed','guidance_scale','num_inference_steps'].includes(row.target)?[[row.target,row.target]]:[])]);field('type','Value type',[['ratio','Aspect ratio W:H'],['text','Text'],['integer','Whole number'],['number','Number'],['boolean','On / off']]);field('value','Fixed value or $1 (blank = captured value)');
                  for(const [name,title] of [['enabled','Enabled'],['remove','Remove matched command from creative prompt']]){const l=document.createElement('label');l.className='checkline';const c=document.createElement('input');c.type='checkbox';c.checked=!!row[name];c.onchange=()=>{row[name]=c.checked;sync();};l.append(c,document.createTextNode(title));card.append(l);}
                  const remove=document.createElement('button');remove.type='button';remove.textContent='Remove mapping';remove.onclick=()=>{rows.splice(index,1);sync();render();};card.append(remove);editor.append(card);
                });
                const add=document.createElement('button');add.type='button';add.textContent='Add mapping';add.onclick=()=>{rows.push({name:'Custom aspect command',mode:'command',pattern:'--ratio',target:'aspect_ratio',type:'ratio',value:'',enabled:true,remove:true});sync();render();};editor.append(add);
              };const reload=()=>{try{rows=JSON.parse(input.value||'[]');}catch{rows=[];}render();};input.addEventListener('change',reload);reload();
              const preview=document.createElement('div');preview.className='rule-preview';const sample=document.createElement('textarea');sample.rows=2;sample.placeholder='Test a prompt: Make it portrait output --ar 9:16';const test=document.createElement('button');test.type='button';test.textContent='Test extraction (no generation)';const out=document.createElement('p');out.setAttribute('role','status');test.onclick=async()=>{test.disabled=true;out.textContent='Checking…';try{const x=await api('/api/v15/admin/prompt-rules/preview',{method:'POST',body:{prompt:sample.value,fields:form.elements.prompt_extraction_variables.value,rules:rows}});out.textContent='Aspect: '+(x.geometry.aspect_ratio||'No override')+' · mapped fields: '+Object.entries(x.provider_params||{}).map(([k,v])=>k+' = '+v).join(', ')+' · remaining prompt: '+x.prompt;}catch(e){out.textContent=e.message;}finally{test.disabled=false;}};preview.append(sample,test,out);label.append(preview);
            }
          });
          const actions=document.createElement("div");actions.className="formactions";
          const output=document.createElement("div");output.className="preset-preview";
          actions.append(action("Test settings",()=>verify(group,null,false,output)),
            action("Ask AI to fix settings",()=>window.TankRepair?.fromSettings(group,currentFailure)));
          panel.append(actions,output);
        });
        const save = document.createElement("button"); save.type = "submit"; save.textContent = "Save settings"; form.append(save);
        const helper = document.createElement("section"); helper.className = "prompt-rules-assistant";
        helper.innerHTML = '<h3>Draft prompt rules with AI</h3><p class="formhint">Describe extraction or rewrite behavior. The assistant fills settings for review; it does not save them.</p><label>Requested change<textarea data-assistant-request rows="3" placeholder="Example: only extract an explicit --ar value; keep other text unchanged."></textarea></label><div class="formactions"><button type="button" data-draft-prompt-rules>Draft with internal AI</button></div><pre data-assistant-result hidden></pre>';
        form.querySelector('[data-settings-panel="Prompt handling"]').append(helper);
        const note = document.createElement("p"); note.className = "formhint"; note.textContent = "Prompt extraction defaults to aspect ratio only. Prompt rewriting stays off unless enabled and model IDs are selected; a query override can enable one request. Rewrite instructions cannot override safety or provider validation. Review changes before saving."; form.querySelector('[data-settings-panel="Prompt handling"]').append(note);
        form.onsubmit = async (event) => {
          event.preventDefault(); const values = collect();
          if (!await verify(activeGroup)) return;
          const task=window.TankTasks?.begin("Save settings",{page:"admin"}); message.textContent="Saving…";
          try { const saved = await api(path, {method:"PUT", headers:{"content-type":"application/json"}, body:JSON.stringify(values)}); const persisted=await api(path);
            if(Object.keys(values).some(key=>JSON.stringify(saved.values[key])!==JSON.stringify(persisted.values[key]))) throw new Error("Saved values changed before readback.");
            message.textContent = "Saved and verified. New requests will use these settings.";
            Object.assign(data.values, persisted.values);
            window.dispatchEvent(new Event("tank-settings-saved"));
            task?.complete("Settings saved and verified"); }
          catch (error) { message.textContent = "Save failed: " + error.message;task?.fail(error.message); }
        };
        helper.querySelector("[data-draft-prompt-rules]").onclick = async (event) => {
          const button = event.currentTarget, result = helper.querySelector("[data-assistant-result]");
          const requestText = helper.querySelector("[data-assistant-request]").value.trim();
          if (!requestText) { message.textContent = "Describe the prompt-rule change first."; return; }
          button.disabled = true; button.textContent = "Drafting…"; result.hidden = false; result.textContent = "Asking the configured internal AI…";
          try {
            const reply = await api("/api/agent-control/assistant", {method:"POST", body:{message:
              "Return only a JSON object with keys prompt_extraction_variables, prompt_extraction_rules, prompt_enhancement_enabled, prompt_enhancement_models, and prompt_rewrite_instruction. " +
              "prompt_extraction_variables must be a JSON-encoded string containing an array of supported names from " +
              "[aspect_ratio, megapixels, resolution, match, imb, metadata, exif]. Default to [aspect_ratio] unless requested otherwise. " +
              "prompt_extraction_rules is an array of mappings {name,mode:command|regex,pattern,target,type:ratio|text|integer|number|boolean,value,enabled,remove}. Keep preloaded fields and add mappings only when requested. prompt_rewrite_instruction must be plain text; prompt_enhancement_enabled must be boolean; prompt_enhancement_models must be a string. No markdown fences. Current rules: " + form.elements.prompt_extraction_rules.value + ". Current enabled fields: " + form.elements.prompt_extraction_variables.value + ". User request: " + requestText, include_system:false}});
            const answer = String(reply.answer || reply.message || "").trim();
            const match = answer.match(/\{[\s\S]*\}/);
            if (!match) throw new Error(answer || "The internal AI returned no settings.");
            const proposed = JSON.parse(match[0]);
            if (typeof proposed.prompt_extraction_variables === "string") form.elements.prompt_extraction_variables.value = proposed.prompt_extraction_variables;
            else if (Array.isArray(proposed.prompt_extraction_variables)) form.elements.prompt_extraction_variables.value = JSON.stringify(proposed.prompt_extraction_variables);
            if (Array.isArray(proposed.prompt_extraction_rules)) { form.elements.prompt_extraction_rules.value=JSON.stringify(proposed.prompt_extraction_rules);form.elements.prompt_extraction_rules.dispatchEvent(new Event('change')); }
            form.elements.prompt_extraction_variables.dispatchEvent(new Event('change'));
            if (typeof proposed.prompt_enhancement_enabled === "boolean") form.elements.prompt_enhancement_enabled.checked = proposed.prompt_enhancement_enabled;
            if (typeof proposed.prompt_enhancement_models === "string") form.elements.prompt_enhancement_models.value = proposed.prompt_enhancement_models;
            if (typeof proposed.prompt_rewrite_instruction === "string") form.elements.prompt_rewrite_instruction.value = proposed.prompt_rewrite_instruction;
            result.textContent = "Draft loaded into the settings fields. Review it, then use Save settings."; message.textContent = "AI draft ready for review; nothing has been saved yet.";
          } catch (error) { result.textContent = "AI draft failed: " + error.message; }
          finally { button.disabled = false; button.textContent = "Draft with internal AI"; }
        };
      } catch (error) { if(current===generation)message.textContent = "Could not load settings: " + error.message; }
      finally { if(current===generation)load.disabled=false; }
    };
  },
};
