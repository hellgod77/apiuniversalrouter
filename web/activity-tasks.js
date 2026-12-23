"use strict";
(() => {
  const toggle = document.getElementById("activityToggle");
  const popover = document.getElementById("activityPopover");
  const count = document.getElementById("activityCount");
  const list = document.getElementById("activityItems");
  const clear = document.getElementById("activityClear");
  const live = document.getElementById("activityLive");
  const tasks = new Map(), dismissed = new Set();
  let signedIn = false;

  function setOpen(open) {
    popover.hidden = !open;
    toggle.setAttribute("aria-expanded",String(open));
  }
  function render() {
    const items = [...tasks.values()].filter(task => !dismissed.has(task.id))
      .sort((a,b) => b.updated-a.updated).slice(0,20);
    const running = items.filter(task => task.state==="running").length;
    toggle.hidden = !signedIn && !items.length;
    toggle.classList.toggle("has-running-tasks",running>0);
    count.textContent=String(running || items.length);
    toggle.setAttribute("aria-label",running?"Tasks · "+running+" running":"Tasks");
    const opened=new Set([...list.querySelectorAll("details[open]")].map(el=>el.parentElement.dataset.taskId));
    list.replaceChildren();
    for (const task of items) {
      const row=document.createElement("article");
      row.className="activity-row "+task.state;
      row.dataset.taskId=task.id;
      function jump(text,page) {
        const button=document.createElement("button");
        button.type="button";button.className="activity-item";button.textContent=text;
        button.onclick=()=>{
          setOpen(false);
          window.dispatchEvent(new CustomEvent("tank-open-task",{detail:{page,tab:task.tab,requestId:task.requestId,session:task.session}}));
        };
        row.append(button);
      }
      jump(task.label+" — "+task.message,task.page);
      if(task.requestId && task.page!=="logs")jump("Open request log","logs");
      const details=document.createElement("details"), summary=document.createElement("summary"), history=document.createElement("pre");
      details.open=opened.has(task.id);
      summary.textContent="Progress and details";history.className="activity-log";
      history.textContent=task.history.slice(-30).join("\n") || task.message;
      details.append(summary,history);row.append(details);
      if(task.state!=="running"){
        const remove=document.createElement("button");
        remove.type="button";remove.className="activity-clear-one";remove.textContent="Clear";
        remove.onclick=()=>{dismissed.add(task.id);render()};
        row.append(remove);
      }
      list.append(row);
    }
    if(!items.length)list.textContent="No recent tasks.";
    clear.disabled=!items.some(task=>task.state!=="running");
  }
  function change(task,state,message,announce=true) {
    if(task.state===state && task.message===message)return;
    task.state=state;task.message=message;task.updated=Date.now();
    task.history.push(new Date().toLocaleTimeString()+" · "+message);
    if(announce)live.textContent=task.label+" — "+message;
    render();
  }
  function begin(label,options={}) {
    const id=Array.from(crypto.getRandomValues(new Uint8Array(16)),byte=>byte.toString(16).padStart(2,"0")).join("");
    const task={id,label,page:options.page||"status",tab:options.tab||"",requestId:options.requestId||"",state:"running",message:"Starting…",history:[],updated:Date.now()};
    tasks.set(id,task);live.textContent=label+" started.";render();
    return {id,
      attachSession(session){task.session=session;render()},
      attachRequest(requestId){if(requestId){task.requestId=requestId;render()}},
      progress(message){change(task,"running",message||"Working…")},
      complete(message){change(task,"done",message||"Done")},
      fail(message){change(task,"failed",message||"Error")},
    };
  }
  function syncRemote(payload) {
    const now=Date.now(),seen=new Set();
    for(const row of payload?.items || []){
      if(!row.request_id)continue;
      const id="remote-"+row.request_id,updated=Number(row.updated_at||row.created_at||0)*1000;
      const state=row.status==="complete"?"done":row.status==="failed"?"failed":"running";
      const message=row.error||String(row.stage||"Working").replaceAll("_"," ");
      const own=(row.ui_task_id && tasks.get(row.ui_task_id))
        || [...tasks.values()].find(task=>!task.id.startsWith("remote-") && task.requestId===row.request_id);
      if(own){
        own.requestId=row.request_id;
        if(own.state==="running" && own.message!==message){
          own.message=message;
          own.history.push(new Date().toLocaleTimeString()+" · "+message);
          own.updated=updated||now;
        }
        tasks.delete(id);
        continue;
      }
      if(updated && now-updated>(state==="running"?900000:120000))continue;
      seen.add(id);
      const previous=tasks.get(id);
      const history=previous?.history||[];
      if(!previous || previous.message!==message)history.push(new Date().toLocaleTimeString()+" · "+message);
      tasks.set(id,{id,requestId:row.request_id,label:[row.model||row.provider||"Request",row.endpoint].filter(Boolean).join(" · "),
        page:"logs",state,message,history,updated:updated||now});
    }
    for(const [id,task] of tasks)if(id.startsWith("remote-")&&!seen.has(id)&&task.state==="running"&&now-task.updated>900000)tasks.delete(id);
    render();
  }
  toggle.onclick=()=>setOpen(popover.hidden);
  document.addEventListener("click",event=>{if(!event.target.closest("#activityToggle,#activityPopover"))setOpen(false)});
  clear.onclick=()=>{for(const task of tasks.values())if(task.state!=="running")dismissed.add(task.id);render()};
  window.TankTasks={begin,syncRemote,setSignedIn(value){
    signedIn=Boolean(value);
    if(!signedIn){tasks.clear();dismissed.clear();setOpen(false);live.textContent="";}
    render();
  },clearRemote(){
    for(const task of tasks.values())if(task.id.startsWith("remote-") && task.state!=="running")dismissed.add(task.id);render();
  }};
})();
