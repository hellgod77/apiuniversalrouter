(() => {
  const valueProperty = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype,"value");
  const editors = new WeakMap();
  const defaults = {string:"",number:0,boolean:false,object:{},array:[],null:null};
  const make = (tag,text) => {
    const element = document.createElement(tag);
    if (text !== undefined) element.textContent = text;
    return element;
  };
  const typeOf = value => value === null ? "null" : Array.isArray(value) ? "array" : typeof value;

  function mount(carrier) {
    carrier.hidden = true;
    const holder = make("div");
    holder.className = "field-editor";
    (carrier.parentElement.tagName === "LABEL" ? carrier.parentElement : carrier).after(holder);
    let model;
    let schema = {};
    const rootType = carrier.dataset.fields === "array" ? "array" : "object";
    const raw = () => valueProperty.get.call(carrier);
    const persist = () => valueProperty.set.call(carrier,JSON.stringify(model));
    const read = () => {
      try { model = JSON.parse(raw()); }
      catch (_) { model = structuredClone(defaults[rootType]); }
      if (typeOf(model) !== rootType) model = structuredClone(defaults[rootType]);
    };
    const button = (label,fn) => {
      const b = make("button",label);
      b.type = "button";
      b.className = "secondary";
      b.onclick = fn;
      return b;
    };
    const field = (label,node) => {
      const wrapper = make("label",label);
      wrapper.append(node);
      return wrapper;
    };
    function draw() {
      holder.replaceChildren();
      drawContainer(holder,model,0,schema);
    }
    function drawContainer(parent,collection,level,properties) {
      const array = Array.isArray(collection);
      for (const [index,value] of Object.entries(collection)) {
        const row = make("div");
        row.className = "field-editor-row";
        const key = array ? Number(index) : index;
        const spec = properties[index] || {};
        if (!array) {
          const name = make("input");
          name.value = index;
          name.onchange = () => {
            const next = name.value.trim();
            if (!next || Object.hasOwn(collection,next) || ["__proto__","constructor","prototype"].includes(next)) {
              name.value = index;
              return;
            }
            Object.defineProperty(collection,next,{value:collection[key],enumerable:true,writable:true,configurable:true});
            delete collection[key];
            persist();
            draw();
          };
          row.append(field("Field",name));
        }
        const kind = make("select");
        for (const [type,label] of Object.entries({string:"Text",number:"Number",boolean:"On or off",object:"Group",array:"List",null:"Empty"})) {
          kind.add(new Option(label,type));
        }
        kind.value = typeOf(value);
        kind.onchange = () => {
          collection[key] = structuredClone(defaults[kind.value]);
          persist();
          draw();
        };
        row.append(field("Type",kind));
        const set = replacement => { collection[key] = replacement; persist(); };
        if (Array.isArray(spec.enum) && spec.enum.length && !["array","object"].includes(kind.value)) {
          const picker = make("select");
          const values = spec.enum.some(candidate => candidate === value) ? spec.enum : [value,...spec.enum];
          values.forEach((candidate,n) => picker.add(new Option(String(candidate),String(n))));
          picker.value = String(values.findIndex(candidate => candidate === value));
          picker.onchange = () => set(values[Number(picker.value)]);
          row.append(field("Value",picker));
        } else if (["array","object"].includes(kind.value)) {
          const nested = make("details");
          nested.append(make("summary",kind.value === "array" ? "Edit list" : "Edit fields"));
          if (level < 7) drawContainer(nested,value,level+1,{});
          else nested.append(make("p","Nested values are preserved."));
          row.append(nested);
        } else if (kind.value !== "null") {
          const input = make("input");
          if (kind.value === "boolean") {
            input.type = "checkbox";
            input.checked = value;
            input.onchange = () => set(input.checked);
          } else {
            input.type = kind.value === "number" ? "number" : "text";
            if (kind.value === "number") input.step = "any";
            input.value = value;
            input.oninput = () => {
              if (kind.value !== "number" || Number.isFinite(input.valueAsNumber)) {
                set(kind.value === "number" ? input.valueAsNumber : input.value);
              }
            };
          }
          row.append(field("Value",input));
        }
        row.append(button("Remove",() => {
          if (array) collection.splice(key,1);
          else delete collection[key];
          persist();draw();
        }));
        parent.append(row);
      }
      const actions = make("div");
      actions.className = "formactions";
      const available = Object.entries(properties).filter(([name]) => !Object.hasOwn(collection,name));
      if (!array && available.length) {
        const pick = make("select");
        available.forEach(([name]) => pick.add(new Option(name,name)));
        actions.append(field("Provider fields",pick),button("Add selected field",() => {
          const spec = properties[pick.value] || {};
          const type = spec.type === "integer" ? "number" : spec.type;
          collection[pick.value] = structuredClone(spec.default ?? spec.enum?.[0] ?? defaults[type] ?? "");
          persist();draw();
        }));
      }
      actions.append(button(array ? "Add item" : "Add field",() => {
        if (array) collection.push("");
        else {
          let index = 1;
          while (Object.hasOwn(collection,"field_"+index)) index++;
          collection["field_"+index] = "";
        }
        persist();draw();
      }));
      parent.append(actions);
    }
    Object.defineProperty(carrier,"value",{
      configurable:true,get:raw,set(value) {valueProperty.set.call(carrier,value);read();draw();}
    });
    carrier.form?.addEventListener("reset",() => queueMicrotask(() => {read();draw();}));
    editors.set(carrier,{setSchema(properties) {schema=properties || {};draw();}});
    read();draw();
  }
  document.querySelectorAll("textarea[data-fields]").forEach(mount);
  window.TankFieldEditor = {setSchema(field,schema) {editors.get(field)?.setSchema(schema);}};
})();
