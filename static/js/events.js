// ---- eventos da paleta/lista
$('#paletteSearch').addEventListener('input', drawPalette);
$('#palette').addEventListener('click', e => { const b = e.target.closest('[data-type]'); if (b) add(b.dataset.type); });
$('#palette').addEventListener('dragstart', e => { const b = e.target.closest('[data-type]'); if (b) { drag = {new: b.dataset.type}; e.dataTransfer.effectAllowed = 'copy'; e.dataTransfer.setData('text/plain', 'x'); } });
$('#modeForm').addEventListener('click', () => setMode('form'));
$('#modeEntities').addEventListener('click', () => setMode('entities'));
$('#entityList').addEventListener('click', e => {
  const b = e.target.closest('[data-entity]'); if (!b) return;
  selEntity = +b.dataset.entity; selField = -1;
  drawEntities(); syncEntitySettings(); drawList(); drawProps();
});
$('#entityPalette').addEventListener('click', e => {
  const b = e.target.closest('[data-field-type]'); if (b) add(b.dataset.fieldType);
});
$('#createM2M').addEventListener('click', () => {
  const aName = $('#m2mA').value, bName = $('#m2mB').value;
  const a = P.entities.find(e => e.name === aName), b = P.entities.find(e => e.name === bName);
  if (!a || !b) { alert('Crie as duas entidades antes de usar o assistente.'); return; }
  const singular = name => name.replace(/s$/, '');
  let fieldA = singular(aName) + '_id', fieldB = singular(bName) + '_id';
  if (fieldA === fieldB) { fieldA += '_a'; fieldB += '_b'; }
  const name = uniqueName(($('#m2mName').value || (singular(aName) + '_' + bName)).trim(), P.entities);
  const fields = [
    {id:uid(), type:'relation', label:a.label.replace(/s$/, ''), name:fieldA, required:true, width:'half', relationEntity:aName, onDelete:'cascade', unique:false, showInList:true},
    {id:uid(), type:'relation', label:b.label.replace(/s$/, ''), name:fieldB, required:true, width:'half', relationEntity:bName, onDelete:'cascade', unique:false, showInList:true}
  ];
  if ($('#m2mQuantidade').checked) fields.push({id:uid(), type:'number', label:'Quantidade', name:'quantidade', required:true, width:'half', min:1, step:'1', unique:false, showInList:true});
  if ($('#m2mPreco').checked) fields.push({id:uid(), type:'money', label:'Preço unitário', name:'preco_unitario', required:true, width:'half', min:0, unique:false, showInList:true});
  if ($('#m2mObservacao').checked) fields.push({id:uid(), type:'textarea', label:'Observação', name:'observacao', required:false, width:'full', rows:2, unique:false, showInList:false});
  P.entities.push({name, label:($('#m2mLabel').value || (a.label + ' × ' + b.label)).trim(),
    displayField:fieldA, showNavigator:true, uniqueTogether:[fieldA, fieldB], fields});
  selEntity = P.entities.length - 1; selField = 0; changed(true); syncEntitySettings();
});
$('#addEntity').addEventListener('click', () => {
  const name = uniqueName('entidade', P.entities);
  P.entities.push({name, label:'Nova entidade', displayField:'nome', showNavigator:true, fields:[
    {type:'text', label:'Nome', name:'nome', required:true, width:'full', unique:false, showInList:true}
  ]});
  P.sqlite = true; $('#sqlite').checked = true;
  selEntity = P.entities.length - 1; selField = 0;
  changed(true); syncEntitySettings();
});
$('#duplicateEntity').addEventListener('click', () => {
  const entity = currentEntity(); if (!entity) return;
  const copy = JSON.parse(JSON.stringify(entity));
  copy.name = uniqueName(entity.name, P.entities);
  copy.label = entity.label + ' (cópia)';
  P.entities.splice(selEntity + 1, 0, copy);
  selEntity++; changed(true); syncEntitySettings();
});
$('#deleteEntity').addEventListener('click', () => {
  const entity = currentEntity(); if (!entity) return;
  if (!confirm(`Excluir a entidade «${entity.label}» do projeto?`)) return;
  P.entities.splice(selEntity, 1);
  selEntity = Math.min(selEntity, P.entities.length - 1); selField = -1;
  changed(true); syncEntitySettings();
});
$('#entityLabel').addEventListener('input', e => { const entity = currentEntity(); if (!entity) return; entity.label = e.target.value; persist(); setDirty(true); drawEntities(); schedule(); scheduleHistory(); });
$('#entityName').addEventListener('input', e => {
  const entity = currentEntity(); if (!entity) return;
  const old = entity.name; entity.name = e.target.value;
  P.entities.forEach(other => other.fields.forEach(f => { if (f.type==='relation' && f.relationEntity===old) f.relationEntity = entity.name; }));
  persist(); setDirty(true); drawEntities(); schedule(); scheduleHistory();
});
$('#entityNavigator').addEventListener('change', e => { const entity = currentEntity(); if (!entity) return; entity.showNavigator = e.target.checked; changed(true); syncEntitySettings(); });
$('#entityDisplay').addEventListener('change', e => { const entity = currentEntity(); if (!entity) return; entity.displayField = e.target.value; changed(true); syncEntitySettings(); });
$('#list').addEventListener('dragstart', e => { const n = e.target.closest('.node'); if (n) { drag = {from: +n.dataset.i}; e.dataTransfer.setData('text/plain', 'x'); } });
$('#list').addEventListener('dragover', e => {
  e.preventDefault(); document.querySelectorAll('.node.over').forEach(n => n.classList.remove('over'));
  const n = e.target.closest('.node'); if (n) n.classList.add('over');
});
$('#list').addEventListener('drop', e => {
  e.preventDefault(); const n = e.target.closest('.node'); const to = n ? +n.dataset.i : currentItems().length;
  if (drag?.new) add(drag.new, to);
  else if (drag && drag.from != null) { const items = currentItems(); const [c] = items.splice(drag.from, 1); items.splice(to > drag.from ? to - 1 : to, 0, c); setCurrentSel(to > drag.from ? to - 1 : to); changed(true); }
  drag = null;
});
$('#list').addEventListener('dragend', () => document.querySelectorAll('.node.over').forEach(n => n.classList.remove('over')));
$('#list').addEventListener('click', e => {
  const n = e.target.closest('.node'); if (!n) return;
  const i = +n.dataset.i, act = e.target.closest('[data-act]')?.dataset.act;
  if (act === 'del') removeComponent(i);
  else if (act === 'dup') duplicateComponent(i);
  else if (act === 'up') move(i, -1);
  else if (act === 'down') move(i, 1);
  else { setCurrentSel(i); drawList(); drawProps(); }
});
$('#list').addEventListener('keydown', e => {
  const n = e.target.closest('.node'); if (!n) return;
  const i = +n.dataset.i;
  if (e.altKey && e.key === 'ArrowUp') { e.preventDefault(); move(i, -1); }
  else if (e.altKey && e.key === 'ArrowDown') { e.preventDefault(); move(i, 1); }
  else if (e.key === 'Delete') { e.preventDefault(); removeComponent(i); }
  else if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setCurrentSel(i); drawList(); drawProps(); }
});
$('#props').addEventListener('input', e => {
  const k = e.target.dataset.k, c = currentItems()[currentSel()]; if (!k || !c) return;
  c[k] = e.target.type === 'checkbox' ? e.target.checked : e.target.value;
  persist(); setDirty(true); drawEntities(); drawList(); if (mode==='entities') syncEntitySettings(); schedule(); scheduleHistory();
});
document.querySelectorAll('[data-t]').forEach(b => b.addEventListener('shown.bs.tab', () => { tab = b.dataset.t; refresh(); }));
document.querySelectorAll('.viewport').forEach(b => b.addEventListener('click', () => {
  document.querySelectorAll('.viewport').forEach(x => x.classList.remove('active'));
  b.classList.add('active'); $('#pv').style.maxWidth = b.dataset.width;
}));
$('#refreshPreview').addEventListener('click', refresh);
$('#files').addEventListener('change', () => { $('#code').textContent = (window.FILES || {})[$('#files').value] || ''; updateCodeMeta(); });
function download(blob, name){ const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 1000); }
$('#copy').addEventListener('click', async () => { try { await navigator.clipboard.writeText($('#code').textContent); say('Copiado!'); } catch(e){ say('Não foi possível copiar'); } });
$('#downloadFile').addEventListener('click', () => {
  const name = $('#files').value; if (!name) return;
  download(new Blob([(window.FILES || {})[name] || ''], {type:'text/plain;charset=utf-8'}), name.split('/').pop());
});

