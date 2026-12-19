import React from 'react';
import {createRoot} from 'react-dom/client';
import Select from 'react-select';

// The original selects retain their value and change handlers as a no-JS fallback.
function mount(field:HTMLSelectElement) {
  const host = document.createElement('div');
  host.className = 'menu-host menu-' + field.id;
  field.after(host);
  const root = createRoot(host);
  field.classList.add('enhanced');
  let previous:string|null=null;
  function update() {
    host.hidden = field.hidden;
    const key = [field.disabled, field.value, field.length].join('|');
    if (key === previous) return;
    previous = key;
    const options = Array.from(field.options, o => ({value:o.value, label:o.text}));
    root.render(<Select
      unstyled classNamePrefix="choice" aria-label={field.getAttribute('aria-label')??undefined}
      instanceId={field.id} options={options} value={options[field.selectedIndex] ?? null}
      isDisabled={field.disabled || !options.length}
      isSearchable={field.id==='parts' || field.id==='sessions'}
      placeholder={field.id==='sessions'?'No recordings':'Loading…'}
      menuPlacement="auto" maxMenuHeight={270} menuShouldScrollIntoView={false}
      components={{IndicatorSeparator:null}}
      onChange={option => {
        if (!option || field.disabled || field.hidden) return;
        field.value = option.value;
        field.dispatchEvent(new Event('change',{bubbles:true}));
        update();
      }}
    />);
  }
  new MutationObserver(() => {previous=null; update()}).observe(field,{
    childList:true,subtree:true,characterData:true,attributes:true,attributeFilter:['value']
  });
  update();
  return update;
}
const updates = Array.from(document.querySelectorAll<HTMLSelectElement>('#parts,#sessions'),mount);
window.syncMenus = () => updates.forEach(update => update());
