"use strict";
(() => {
  const panel = document.querySelector("#panel-repair-sessions");
  if (!panel) return;
  const history=panel.querySelector("[data-repair-history]");
  const messages=panel.querySelector("[data-repair-messages]");
  const form=panel.querySelector("form");
  const status=panel.querySelector("[role=status]");
  const link=panel.querySelector("[data-repair-trace]");
  const tasks=new Map();
  let id="", selectedLog="", timer, requestSequence=0, sending=false;

  function selectSession(value) {
    id=value;
    selectedLog="";
    clearTimeout(timer);
    messages.replaceChildren();
    load();
  }
  async function load(updateList=true) {
    const seq=++requestSequence;
    try {
      const result=await api("/api/v15/admin/maintenance/conversations"+(id?"?id="+encodeURIComponent(id):""));
      if(seq!==requestSequence)return;
      if(updateList) {
        history.replaceChildren(new Option("New session",""),
          ...(result.items||[]).map(item=>new Option(item.title,item.id)));
        history.value=id;
      }
      messages.replaceChildren(...(result.messages||[]).map(item=>{
        const row=document.createElement("article"), label=document.createElement("strong"), text=document.createElement("p");
        row.className="assistant-message";
        label.textContent=item.role==="user"?"You":"Router AI";
        text.textContent=item.content;
        row.append(label,text);
        return row;
      }));
      const run=result.run;
      if (run?.request_id) selectedLog=run.request_id;
      link.hidden=!selectedLog;
      status.textContent=run?.phase || "";
      form.querySelector("[type=submit]").disabled=sending || run?.status==="running";
      const task=run && tasks.get(run.id);
      if (run?.status==="running") {
        if (task && task.phase!==run.phase) {task.progress(run.phase);task.phase=run.phase;}
        timer=setTimeout(()=>load(false),1600);
      } else if(task) {
        if(run.status==="complete")task.complete("Session ready to review");
        else task.fail(run.phase);
        tasks.delete(run.id);
      }
    } catch(error) {
      if(seq===requestSequence)status.textContent=error.message;
    }
  }
  async function track(result) {
    const task=tasks.get(result.id);
    if(!task)return;
    if(id===result.conversation_id) {
      setTimeout(()=>track(result),3000);
      return;
    }
    try {
      const value=await api("/api/v15/admin/maintenance/conversations?id="+encodeURIComponent(result.conversation_id));
      if(value.run?.status==="running") {
        if(task.phase!==value.run.phase) {task.progress(value.run.phase);task.phase=value.run.phase;}
      } else {
        if(value.run?.status==="complete")task.complete("Session ready to review");
        else task.fail(value.run?.phase||"Repair status unavailable");
        tasks.delete(result.id);
        return;
      }
    } catch(error) { task.progress("Waiting to reconnect"); }
    setTimeout(()=>track(result),3000);
  }
  async function submit(body) {
    if (sending) return;
    sending=true;
    const task=window.TankTasks?.begin("Router AI repair",{page:"workspace",tab:"repair-sessions"});
    status.textContent="Starting repair session…";
    form.querySelector("[type=submit]").disabled=true;
    try {
      const result=await api("/api/v15/admin/maintenance/sessions",{method:"POST",body,taskLabel:false});
      task?.attachSession(result.conversation_id);
      if(task)tasks.set(result.id,task);
      sending=false;
      selectSession(result.conversation_id);
      setTimeout(()=>track(result),3000);
    } catch(error) {
      task?.fail(error.message);
      status.textContent=error.message;
      sending=false;
      form.querySelector("[type=submit]").disabled=false;
    }
  }
  function show(session="") {
    switchPage("workspace");
    const trigger=document.querySelector('#page-workspace [data-panel="repair-sessions"]');
    trigger.click();
    selectSession(session);
  }
  form.addEventListener("submit",async event=>{
    event.preventDefault();
    const files=[...form.elements.attachments.files];
    if(files.length>5 || files.some(file=>file.size>65536)) {
      status.textContent="Choose up to five text files, each at most 64 KB.";
      return;
    }
    const attachments=await Promise.all(files.map(async file=>({name:file.name,text:await file.text()})));
    const message=form.elements.message.value.trim();
    if(!message)return;
    form.elements.message.value="";
    form.elements.attachments.value="";
    await submit({message,conversation_id:id,repair_enabled:form.elements.repair.checked,
                  include_media:form.elements.include_media.checked,attachments});
  });
  history.onchange=()=>selectSession(history.value);
  link.onclick=()=>window.dispatchEvent(new CustomEvent("tank-open-task",{detail:{page:"logs",requestId:selectedLog}}));
  document.querySelector('#page-workspace [data-panel="repair-sessions"]').addEventListener("click",()=>load());
  window.TankRepair={
    show,
    fromRoutes(name,problem) {
      show();form.elements.repair.checked=true;
      submit({message:"Inspect the saved model "+name+" using routing.models.list and models.verify. Use routing.models.test. Repair only confirmed mapping issues via models.compose with the same ID. Preserve the other capabilities, links, grants and settings. Check the saved routes again. Do not start paid jobs. Last validation result: "+problem,
        repair_enabled:true,target_user_id:selectedOwnerId()});
    },
    fromSettings(group,failure) {
      show();
      form.elements.repair.checked=true;
      submit({message:"Review the "+group+" settings using settings.read and settings.test. Explain the checks and repair confirmed technical configuration issues. Last UI check: "+(failure || "No failure recorded."),
        repair_enabled:true,target_user_id:selectedOwnerId()});
    },
    fromLog(requestId) {
      show();
      selectedLog=requestId;
      form.elements.repair.checked=true;
      submit({request_id:requestId,repair_enabled:true,target_user_id:selectedOwnerId()});
    },
  };
})();
