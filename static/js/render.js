function drawEntities(){
  const list = $('#entityList');
  if (!list) return;
  list.innerHTML = P.entities.map((e,i) =>
    `<button class="btn btn-sm ${i===selEntity?'btn-primary':'btn-outline-primary'}" data-entity="${i}">${esc(e.label)} <span class="badge text-bg-secondary">${e.fields.length}</span></button>`).join('')
    || '<span class="small text-body-secondary">Nenhuma entidade.</span>';
  const m2mOptions = P.entities.map(e => `<option value="${esc(e.name)}">${esc(e.label)}</option>`).join('');
  const keepA = $('#m2mA').value, keepB = $('#m2mB').value;
  $('#m2mA').innerHTML = m2mOptions; $('#m2mB').innerHTML = m2mOptions;
  if (keepA) $('#m2mA').value = keepA;
  if (keepB) $('#m2mB').value = keepB; else if (P.entities[1]) $('#m2mB').value = P.entities[1].name;
  $('#entitySettings').classList.toggle('d-none', !currentEntity());
  $('#entityEmpty').classList.toggle('d-none', !!currentEntity());
  $('#entityPalette').innerHTML = ENTITY_FIELD_TYPES.map(type =>
    `<button class="btn btn-sm btn-outline-primary chip" data-field-type="${type}">${T[type][1]} ${T[type][0]}</button>`).join('');
}
function syncEntitySettings(){
  const entity = currentEntity();
  if (!entity) return;
  $('#entityLabel').value = entity.label || '';
  $('#entityName').value = entity.name || '';
  $('#entityNavigator').checked = entity.showNavigator !== false;
  $('#entityDisplay').innerHTML = entity.fields.map(f =>
    `<option value="${esc(f.name)}" ${f.name===entity.displayField?'selected':''}>${esc(f.label || f.name)}</option>`).join('');
}

function drawPalette(){
  const query = ($('#paletteSearch').value || '').toLowerCase();
  const entries = Object.entries(T).filter(([k,v]) => k !== 'relation' && (!query || k.includes(query) || v[0].toLowerCase().includes(query)));
  $('#palette').innerHTML = entries.map(([k,v]) =>
    `<button class="btn btn-sm btn-outline-primary chip" draggable="true" data-type="${k}" title="Adicionar ${esc(v[0])}">${v[1]} ${v[0]}</button>`).join('')
    || '<span class="small text-body-secondary">Nenhum componente encontrado.</span>';
}
function drawList(){
  const items = currentItems(), selected = currentSel();
  $('#componentCount').textContent = items.length;
  const dupBtn = $('#duplicateSelected'); if (dupBtn) dupBtn.disabled = selected < 0;
  $('#list').innerHTML = items.map((c,i) => `
    <div class="node card card-body py-2 mb-2 ${i===selected?'sel':''}" draggable="true" tabindex="0" data-i="${i}" aria-label="${esc(T[c.type][0])}: ${esc(c.label||c.text||c.title||c.name||'')}">
      <div class="d-flex align-items-center gap-1">
        <span aria-hidden="true">${T[c.type][1]}</span>
        <div class="flex-grow-1 text-truncate"><b>${esc(c.label||c.text||c.title||c.name||T[c.type][0])}</b>
          <small class="text-body-secondary">${T[c.type][0]}${c.required?' *':''}${c.width==='half'?' ½':''}</small></div>
        <button class="btn btn-sm btn-outline-secondary" data-act="up" title="Mover para cima" aria-label="Mover para cima" ${i===0?'disabled':''}>↑</button>
        <button class="btn btn-sm btn-outline-secondary" data-act="down" title="Mover para baixo" aria-label="Mover para baixo" ${i===items.length-1?'disabled':''}>↓</button>
        <button class="btn btn-sm btn-outline-secondary" data-act="dup" title="Duplicar" aria-label="Duplicar">⧉</button>
        <button class="btn btn-sm btn-outline-danger" data-act="del" title="Remover" aria-label="Remover">✕</button>
      </div></div>`).join('') ||
    mode === 'entities' ? '<div class="text-center text-body-secondary p-5 border rounded">Adicione campos à entidade acima.</div>' : '<div class="text-center text-body-secondary p-5 border rounded">Adicione componentes pela paleta acima<br>ou escolha um modelo pronto.</div>';
}
function drawProps(){
  const c = currentItems()[currentSel()];
  if (!c) {
    const entity = currentEntity();
    $('#props').innerHTML = entity
      ? `<h6>${esc(entity.label)}</h6><p class="text-body-secondary mb-0">Selecione um campo para editar. O CRUD gerado terá lista, busca, ordenação, paginação, detalhe, edição, exclusão e CSV.</p>`
      : '<p class="text-body-secondary mb-0">Selecione um componente para editar.</p>';
    return;
  }
  const propertyKeys = mode === 'entities' ? [...T[c.type][2], 'unique', 'showInList'] : T[c.type][2];
  const rows = propertyKeys.map(k => {
    const ed = ED[k], v = c[k], id = 'p_' + k;
    if (ed === 'bool') return `<div class="form-check form-switch mb-3"><input class="form-check-input" type="checkbox" id="${id}" data-k="${k}" ${v?'checked':''}><label class="form-check-label" for="${id}">${LB[k]}</label></div>`;
    if (k === 'relationEntity' || k === 'entity') return `<div class="mb-3"><label class="form-label" for="${id}">${LB[k]}</label><select class="form-select" id="${id}" data-k="${k}"><option value="">— escolha —</option>${P.entities.map(e => `<option value="${esc(e.name)}" ${v===e.name?'selected':''}>${esc(e.label)} (${esc(e.name)})</option>`).join('')}</select><div class="form-text">Relação muitos-para-um: este registro aponta para um registro da entidade escolhida.</div></div>`;
    if (Array.isArray(ed)) return `<div class="mb-3"><label class="form-label" for="${id}">${LB[k]}</label><select class="form-select" id="${id}" data-k="${k}">${ed.map(o => `<option value="${esc(o)}" ${String(v??ed[0])===o?'selected':''}>${esc(o || '—')}</option>`).join('')}</select>${k==='onDelete'?'<div class="form-text">restrict bloqueia excluir pai com filhos; cascade exclui filhos; set_null limpa o vínculo.</div>':''}</div>`;
    if (ed === 'area') return `<div class="mb-3"><label class="form-label" for="${id}">${LB[k]}</label><textarea class="form-control" rows="4" id="${id}" data-k="${k}">${esc(v)}</textarea><div class="form-text">Opções repetidas são removidas ao gerar.</div></div>`;
    let inputType = ed === 'num' ? 'number' : 'text';
    if ((k === 'min' || k === 'max') && c.type === 'date') inputType = 'date';
    if ((k === 'min' || k === 'max') && ['number','money'].includes(c.type)) inputType = 'number';
    const hint = k === 'name' ? '<div class="form-text">Use letras minúsculas, números e _. Acentos e duplicados são ajustados no servidor.</div>' : '';
    return `<div class="mb-3"><label class="form-label" for="${id}">${LB[k]}</label><input class="form-control" type="${inputType}" ${inputType==='number'?'step="any" min="0"':''} id="${id}" data-k="${k}" value="${esc(v)}">${hint}</div>`;
  }).join('');
  $('#props').innerHTML = `<h6 class="mb-3">${T[c.type][1]} ${T[c.type][0]}</h6>` + (rows || '<p class="text-body-secondary mb-0">Sem propriedades.</p>');
}
function drawWarnings(warnings){
  const box = $('#warnings');
  if (!warnings || !warnings.length) { box.classList.add('d-none'); box.innerHTML = ''; return; }
  box.classList.remove('d-none');
  box.innerHTML = '<strong>Confira:</strong><ul class="mb-0 ps-3">' + warnings.map(w => `<li>${esc(w)}</li>`).join('') + '</ul>';
}

function schedule(){ clearTimeout(timer); timer = setTimeout(refresh, 350); clearTimeout(validateTimer); validateTimer = setTimeout(validate, 500); }
async function validate(){
  if (validateController) validateController.abort();
  validateController = new AbortController();
  try {
    const data = await (await api('/api/validate', P, 'POST', validateController.signal)).json();
    drawWarnings(data.warnings);
  } catch(e) { if (e.name !== 'AbortError') drawWarnings(['Não foi possível validar: ' + e.message]); }
}
function updateCodeMeta(){
  const name = $('#files').value || '';
  const content = (window.FILES || {})[name] || '';
  $('#codeMeta').textContent = name ? `${name} · ${content.split('\n').length} linhas · ${new Blob([content]).size} bytes` : '';
}
async function refresh(){
  if (tab === 'props') return;
  if (refreshController) refreshController.abort();
  refreshController = new AbortController();
  $('#loading').classList.remove('d-none');
  try {
    if (tab === 'prev') $('#pv').srcdoc = await (await api('/api/render', P, 'POST', refreshController.signal)).text();
    if (tab === 'code') {
      const d = await (await api('/api/preview', P, 'POST', refreshController.signal)).json();
      window.FILES = d.files; drawWarnings(d.warnings);
      const cur = $('#files').value, names = Object.keys(d.files);
      $('#files').innerHTML = names.map(n => `<option value="${esc(n)}" ${n===cur?'selected':''}>${esc(n)}</option>`).join('');
      $('#code').textContent = d.files[$('#files').value] || '';
      updateCodeMeta();
    }
  } catch(e) { if (e.name !== 'AbortError') say('Erro: ' + e.message); }
  finally { $('#loading').classList.add('d-none'); }
}

