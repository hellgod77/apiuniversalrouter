"use strict";

(() => {
  const fields = {
    resize: ["Resize and fit", {
      none:"Keep original dimensions", contain:"Fit inside without cropping", pad:"Fill canvas with padding",
      crop:"Crop to fill canvas", stretch:"Stretch to exact dimensions",
    }],
    size_source: ["Target dimensions", {request:"Use the request size",fixed:"Set a fixed width and height"}],
    sharpen: ["Sharpening", {off:"None",light:"Light",strong:"Strong"}],
    format: ["Output file format", {inherit:"Follow router delivery settings",png:"PNG",jpeg:"JPEG",webp:"WebP"}],
    engine: ["Upscaling method", {pillow:"Resize with Tank",endpoint:"Use a separate upscaler service"}],
    camera: ["Metadata to add", {off:"None",iphone:"Apple iPhone",samsung:"Samsung Galaxy",custom:"Custom EXIF fields"}],
  };
  const metadata = {
    make:"Camera manufacturer",model:"Camera model",aperture:"Aperture",datetime:"Capture date and time",
    artist:"Artist",copyright:"Copyright",description:"Image description",software:"Software",location:"Location note in description",
  };
  function select(options, value="") {
    const el=document.createElement("select");
    for(const [id,label] of Object.entries(options))el.add(new Option(label,id));
    if(Object.hasOwn(options,value))el.value=value;
    return el;
  }
  function button(text, action) {
    const el=document.createElement("button");
    el.type="button";el.textContent=text;el.addEventListener("click",action);return el;
  }
  function field(parent,title,input) {
    const el=document.createElement("label");
    input.setAttribute("aria-label",title);
    el.append(document.createTextNode(title),input);parent.append(el);return el;
  }
  function hint(text) {
    const el=document.createElement("p");el.className="formhint";el.textContent=text;return el;
  }
  function preview(result, area) {
    area.replaceChildren();
    if (!result?.image)return;
    const img=document.createElement("img");img.src=result.image;img.alt="Processed sample";
    const tags=Object.entries(result.written || {}).map(([name,value])=>(metadata[name] || name)+": "+value);
    area.append(img,hint([result.format,result.width+" × "+result.height,...tags].join(" · ")));
  }
  function mount(container, presets, defaultSelect, test, draft) {
    const rows=structuredClone(presets || []);
    const picker=select({});
    field(container,"Preset to edit",picker);
    const editArea=document.createElement("section");
    const toolbar=document.createElement("div");toolbar.className="formactions";
    container.append(toolbar,editArea);
    let selected=rows[0]?.id || "";
    function refreshOptions(){
      const current=defaultSelect.value;
      const options=rows.map(row=>[row.id,row.label]);
      picker.replaceChildren(new Option("Choose a preset",""),...options.map(([id,label])=>new Option(label,id)));
      defaultSelect.replaceChildren(new Option("No default preset",""),...options.map(([id,label])=>new Option(label,id)));
      picker.value=selected;
      defaultSelect.value=options.some(([id])=>id===current)?current:"";
    }
    function add(copy){
      if(rows.length>=24)return;
      selected="preset-"+crypto.randomUUID().slice(0,16);
      rows.push({...structuredClone(copy || {resize:"pad",size_source:"request",sharpen:"off",format:"inherit",
        engine:"pillow",camera:"off",quality:95,allow_upscale:true,exif:{}}),
        id:selected,label:copy?copy.label.slice(0,64)+" copy":"New image preset"});
      refreshOptions();draw();
    }
    function draw(){
      editArea.replaceChildren();
      const row=rows.find(item=>item.id===selected);
      if(!row){editArea.append(hint("Use Add preset to set the output size, file type, or EXIF metadata."));return;}
      row.exif ||= {};
      const output=document.createElement("div");output.className="preset-preview";
      const grid=document.createElement("div");grid.className="settings-control-grid";
      const textInput=(group,name,key,value="",type="text")=>{
        const input=document.createElement("input");input.type=type;input.value=value;
        input.oninput=()=>{row[key]=input.type==="number"?Number(input.value):input.value;};
        return [input,field(group,name,input)];
      };
      const [name]=textInput(grid,"Preset name","label",row.label);
      name.required=true;name.maxLength=72;name.addEventListener("input",refreshOptions);
      const choices={};
      for(const [key,[title,options]] of Object.entries(fields)){
        const control=select(options,row[key] || (key==="size_source"?"request":""));
        choices[key]={control,label:field(grid,title,control)};
        control.onchange=()=>{row[key]=control.value;visibility();};
      }
      const [width,widthLabel]=textInput(grid,"Width in pixels","width",row.width || "", "number");
      const [height,heightLabel]=textInput(grid,"Height in pixels","height",row.height || "", "number");
      for(const input of [width,height]){input.min="1";input.max="12000";}
      const [quality,qualityLabel]=textInput(grid,"JPEG or WebP quality (1–100)","quality",row.quality ?? 95,"number");
      quality.min="1";quality.max="100";
      const [,endpointLabel]=textInput(grid,"Upscaler service URL","endpoint",row.endpoint || "","url");
      const upscale=document.createElement("input");upscale.type="checkbox";upscale.checked=row.allow_upscale!==false;
      const upscaleLabel=field(grid,"Allow enlargement",upscale);upscaleLabel.className="checkline";
      upscale.onchange=()=>{row.allow_upscale=upscale.checked;visibility();};
      const palette=document.createElement("select");
      for(const [value,label] of [["","Use the image edge color"],["#000000","Black"],["#ffffff","White"],["custom","Custom"]])
        palette.add(new Option(label,value));
      palette.value=["","#000000","#ffffff"].includes(row.background || "")?row.background || "":"custom";
      const paletteLabel=field(grid,"Padding color",palette);
      const [color,colorLabel]=textInput(grid,"Custom padding color","background",row.background || "#808080","color");
      palette.onchange=()=>{row.background=palette.value==="custom"?color.value:palette.value;visibility();};
      const exif=document.createElement("fieldset");exif.className="settings-control-grid";
      for(const [key,title] of Object.entries(metadata)){
        const input=document.createElement("input");
        if(key==="datetime"){
          input.type="datetime-local";input.step="1";
          const stored=row.exif[key] || "";
          input.value=stored?stored.slice(0,10).replaceAll(":","-")+"T"+stored.slice(11):"";
          input.oninput=()=>{
            const [day,clock]=input.value.split("T");
            row.exif[key]=day?day.replaceAll("-",":")+" "+(clock.length===5?clock+":00":clock):"";
          };
        }else{
          input.type="text";input.value=row.exif[key] || "";input.maxLength=512;
          input.oninput=()=>{row.exif[key]=input.value;};
        }
        if(key==="make" || key==="model"){
          const updateCameraHint=()=>{
            const camera=choices.camera.control.value;
            input.placeholder=({iphone:{make:"Apple",model:"iPhone"},samsung:{make:"Samsung",model:"Samsung Galaxy"}}[camera] || {})[key] || "";
          };
          choices.camera.control.addEventListener("change",updateCameraHint);
          updateCameraHint();
        }
        if(key==="aperture")input.placeholder="For example, f/2.8";
        field(exif,title,input);
      }
      const explanations=hint("Tank resizes images locally. A separate upscaler receives the generated image only when the target is larger.");
      const actions=document.createElement("div");actions.className="formactions";
      const testEndpoint=button("Test upscaler service",()=>test(row,true,output));
      actions.append(button("Preview on sample image",()=>test(row,false,output)),testEndpoint,
        button("Duplicate preset",()=>add(row)),button("Remove preset",()=>{
          if(!confirm("Remove "+row.label+" from the editor? Save to apply the change."))return;
          rows.splice(rows.indexOf(row),1);selected=rows[0]?.id || "";refreshOptions();draw();
        }));
      const assist=document.createElement("details");
      const summary=document.createElement("summary");summary.textContent="Edit this preset with AI";
      const request=document.createElement("textarea");request.rows=2;request.maxLength=2000;
      request.placeholder="Example: Make it a 1080 × 1350 portrait, add white margins, and output JPEG at quality 90.";
      assist.append(summary);field(assist,"Describe the preset changes",request);
      const ask=button("Fill controls with Router AI",async()=>{
        if(!request.value.trim())return;
        ask.disabled=true;
        try{
          const changes=await draft(row,request.value.trim());
          if(changes){Object.assign(row,changes,{id:row.id});refreshOptions();draw();}
        }finally{ask.disabled=false;}
      });
      assist.append(ask);
      function visibility(){
        const resizing=choices.resize.control.value!=="none";
        const fixed=resizing && choices.size_source.control.value==="fixed";
        choices.size_source.label.hidden=upscaleLabel.hidden=choices.engine.label.hidden=!resizing;
        widthLabel.hidden=heightLabel.hidden=!fixed;
        qualityLabel.hidden=!["jpeg","webp"].includes(choices.format.control.value);
        endpointLabel.hidden=testEndpoint.hidden=!resizing || choices.engine.control.value!=="endpoint";
        paletteLabel.hidden=!resizing || choices.resize.control.value!=="pad";
        colorLabel.hidden=paletteLabel.hidden || palette.value!=="custom";
        exif.hidden=choices.camera.control.value==="off";
      }
      visibility();
      editArea.append(grid,explanations,exif,assist,actions,output);
    }
    picker.onchange=()=>{selected=picker.value;draw();};
    toolbar.append(button("Add preset",()=>add()));
    refreshOptions();draw();
    return rows;
  }
  function mountPage(form,api,path){
    const status=form.querySelector("[role=status]");
    const editor=form.querySelector("#imagePresetEditor");
    const save=form.querySelector('[type="submit"]');
    const defaults=form.elements.default_preset;
    const tab=document.querySelector('[data-panel="image-presets"]');
    let rows=null;
    const testRequest=(profile,endpoint=false)=>api(path+"/test",{
      method:"POST",body:{group:"Image processing",profile,test_endpoint:endpoint},taskLabel:"Preview image preset",
    });
    async function load(){
      if(rows)return;
      save.disabled=true;status.textContent="Loading presets…";
      try{
        const values=(await api(path)).values;
        rows=mount(editor,values.image_output_profiles,defaults,async (row,endpoint,output)=>{
          status.textContent=endpoint?"Testing upscaler…":"Preparing a sample…";
          try{
            const result=await testRequest(row,endpoint);
            preview(result.preview,output);status.textContent="Preview ready.";
          }catch(error){status.textContent=error.message;}
        },async (row,request)=>{
          status.textContent="Asking Router AI to fill the controls…";
          try{
            const {endpoint:ignored,...visible}=row;
            const reply=await api("/api/agent-control/assistant",{method:"POST",taskLabel:"Draft image preset",
              body:{message:"Update this image preset and return only one JSON object with its fields. Keep the preset ID. "+
                  "Allowed resize choices: none, contain, pad, crop, stretch. size_source is request or fixed. "+
                  "format is inherit, png, jpeg or webp. sharpen is off, light or strong. "+
                  "quality is 1–100. background is a hex color or empty. allow_upscale is a boolean. "+
                  "camera is off, iphone, samsung or custom; exif is an object with make, model, aperture, artist, copyright, description, software, datetime or location. "+
                  "Keep the current upscaler engine. Current preset: "+JSON.stringify(visible)+". Requested change: "+request,
                include_system:false}});
            const match=String(reply.answer || reply.message || "").match(/\{[\s\S]*\}/);
            if(!match)throw Error("Router AI did not return preset controls. Describe the size and output format you want.");
            const changes={...row,...JSON.parse(match[0]),engine:row.engine,endpoint:row.endpoint,id:row.id};
            await testRequest(changes);
            status.textContent="Draft controls filled in. Preview the image or save the preset.";
            return changes;
          }catch(error){status.textContent=error.message;return null;}
        });
        defaults.value=values.default_image_output_profile || "";
        status.textContent="";save.disabled=false;
      }catch(error){status.textContent="Could not load presets. "+error.message;}
    }
    window.TankImageSettings.loadPresets=load;
    tab.addEventListener("click",load);
    form.onsubmit=async event=>{
      event.preventDefault();
      if(!rows)return;
      save.disabled=true;status.textContent="Saving presets…";
      try{
        await api(path,{method:"PUT",body:{image_output_profiles:rows,default_image_output_profile:defaults.value},
          taskLabel:"Save image presets"});
        status.textContent="Image presets saved.";
        window.dispatchEvent(new Event("tank-settings-saved"));
      }catch(error){status.textContent=error.message;}
      finally{save.disabled=false;}
    };
  }
  window.TankImageSettings={preview,select,button,field,mountPage};
})();
