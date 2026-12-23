"use strict";

window.TankRoutingRules = (() => {
  const {select,button,field}=window.TankImageSettings;
  const form=document.querySelector("#modelRouterForm");
  const area=document.querySelector("#routerRuleRows");
  const sample=form.elements.rule_test_capability;
  let currentId=null;

  function bindings() {
    const result={};
    for(const checkbox of form.querySelectorAll("[data-router-cap]:checked")){
      const bucket=result[checkbox.dataset.routerCap] ||= [];
      bucket.push(checkbox.value.startsWith("local:")?checkbox.value:Number(checkbox.value));
    }
    return result;
  }
  function capabilities(){
    const routes=bindings();
    return Object.fromEntries(ROUTER_CAPABILITIES.filter(([key])=>routes[key]?.length).map(([key,label])=>[key,label]));
  }
  function routes(capability){
    return Object.fromEntries([...form.querySelectorAll("[data-router-cap]:checked")]
      .filter(input=>input.dataset.routerCap===capability)
      .map(input=>[input.value,input.parentElement.querySelector("span")?.firstChild?.textContent || input.value]));
  }
  function updateSelect(control,choices,value,placeholder="Choose…") {
    control.replaceChildren(new Option(placeholder,""),...Object.entries(choices).map(([key,label])=>new Option(label,key)));
    control.value=Object.hasOwn(choices,value)?value:"";
  }
  function sync(){
    const choices=capabilities();
    updateSelect(sample,choices,sample.value);
    form.querySelector("[data-router-image-options]").hidden=!(choices["images.generate"] || choices["images.edit"]);
    for(const row of area.children){
      const cap=row.querySelector("[data-rule-cap]");
      const target=row.querySelector("[data-rule-target]");
      updateSelect(cap,choices,cap.value);
      updateSelect(target,routes(cap.value),target.value);
    }
  }
  function add(rule={}){
    if(area.children.length>=20)return;
    const row=document.createElement("div");
    row.className="rule-row";
    const cap=select({"":"Choose capability",...capabilities()},rule.capability || "");
    cap.dataset.ruleCap="";
    const target=select({"":"Choose route",...routes(cap.value)},rule.profile_id || "");
    target.dataset.ruleTarget="";
    const match=document.createElement("input");
    match.dataset.ruleMatch="";match.maxLength=200;match.value=rule.contains || "";
    match.placeholder="Leave empty to match any request";
    const instruction=document.createElement("textarea");
    instruction.rows=2;instruction.maxLength=2000;instruction.value=rule.instruction || "";
    field(row,"Capability",cap);
    field(row,"When the prompt contains",match);
    field(row,"Use saved route",target);
    field(row,"Instruction (optional)",instruction);
    cap.onchange=()=>updateSelect(target,routes(cap.value),"");
    const actions=document.createElement("div");
    actions.className="formactions";
    actions.append(button("Move up",()=>{if(row.previousElementSibling)area.insertBefore(row,row.previousElementSibling);}),
      button("Remove rule",()=>row.remove()));
    row.append(actions);area.append(row);
  }
  function read(){
    return {
      routing_rules:[...area.children].map(row=>({
        capability:row.querySelector("[data-rule-cap]").value,profile_id:row.querySelector("[data-rule-target]").value,
        contains:row.querySelector("[data-rule-match]").value,instruction:row.querySelector("textarea").value,
      })),
      image_output_profile:form.elements.image_output_profile.value,
      technical_repair:form.elements.technical_repair.checked,
      repair_prompt_rewrite:form.elements.repair_prompt_rewrite.checked,
    };
  }
  function reset(policy={}){
    currentId=form.elements.id.value;
    area.replaceChildren();
    (policy.routing_rules || []).forEach(add);
    form.elements.image_output_profile.value=policy.image_output_profile || "";
    form.elements.technical_repair.checked=Boolean(policy.technical_repair);
    form.elements.repair_prompt_rewrite.checked=Boolean(policy.repair_prompt_rewrite);
    sync();
  }
  form.querySelector("[data-add-routing-rule]").onclick=()=>add();
  form.querySelector("#routerBindings").addEventListener("change",sync);
  form.querySelector("[data-test-routing-rules]").onclick=async()=>{
    const status=form.querySelector("[data-rule-test-status]");
    status.textContent="Testing…";
    try{
      const result=await api("/api/v15/model-routers/test",{method:"POST",taskLabel:"Test routing rules",body:scopedBody({
        bindings:bindings(),policy:read(),capability:sample.value,prompt:form.elements.rule_test_prompt.value,
        ai_routing_enabled:form.elements.ai_routing_enabled.checked})});
      const label=routes(sample.value)[result.profile_id] || result.profile_id;
      status.textContent=(result.rule?"Rule "+result.rule:"First saved route")+" → "+label+
        (result.ai_routing_skipped?" (AI routing was skipped for this preview.)":"");
    }catch(error){status.textContent=error.message;}
  };
  return {bindings,read,reset,sync,modelId:()=>currentId};
})();
