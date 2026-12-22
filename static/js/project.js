// ---- projeto
$('#pname').addEventListener('input', e => { P.name = e.target.value; persist(); setDirty(true); schedule(); scheduleHistory(); });
$('#theme').addEventListener('change', e => { P.theme = e.target.value; changed(true); });
$('#sqlite').addEventListener('change', e => { P.sqlite = e.target.checked; changed(true); });
$('#mode').addEventListener('click', () => {
  const h = document.documentElement;
  const next = h.getAttribute('data-bs-theme') === 'dark' ? 'light' : 'dark';
  h.setAttribute('data-bs-theme', next);
  try { localStorage.setItem('gerador:theme', next); } catch(e){}
});
function sync(){ $('#pname').value = P.name || ''; $('#theme').value = P.theme || 'primary'; $('#sqlite').checked = P.sqlite !== false; }
function setProject(p, isDirty=false){
  P = sanitizeProject(p); sel = -1; selEntity = P.entities.length ? 0 : -1; selField = -1;
  history = [JSON.stringify(P)]; future = [];
  persist(); sync(); setMode(P.entities.length && !P.components.some(c => ENTITY_FIELD_TYPES.includes(c.type)) ? 'entities' : 'form');
  schedule(); setDirty(isDirty); updateHistoryButtons();
}
$('#newProject').addEventListener('click', () => {
  if ((P.components.length || P.entities.length || dirty) && !confirm('Começar um projeto novo? O rascunho atual será substituído.')) return;
  setProject({name:'Meu App', theme:'primary', sqlite:true, components:[], entities:[]}, true);
});
$('#undo').addEventListener('click', undo);
$('#redo').addEventListener('click', redo);
async function loadPresets(){
  if (!presetsCache) presetsCache = await (await api('/api/presets')).json();
  return presetsCache;
}
$('#presets').addEventListener('focus', async () => {
  try {
    const presets = await loadPresets();
    $('#presets').innerHTML = '<option value="">Modelos prontos…</option>' + Object.keys(presets).map(k => `<option value="${esc(k)}">${esc(presets[k].name || k)}</option>`).join('');
  } catch(e){ say('Erro: ' + e.message); }
});
$('#presets').addEventListener('change', async e => {
  const k = e.target.value; e.target.value = ''; if (!k) return;
  if ((P.components.length || P.entities.length) && !confirm('Substituir o projeto atual pelo modelo?')) return;
  try { setProject((await loadPresets())[k], true); } catch(err){ say('Erro: ' + err.message); }
});
async function refreshOpenList(){
  const list = await (await api('/api/projects')).json();
  $('#open').innerHTML = '<option value="">Abrir projeto…</option>' + list.map(p =>
    `<option value="${esc(p.id)}" title="${esc(p.updated_at || '')}">${esc(p.name)} (${p.component_count ?? 0})</option>`).join('');
}
$('#open').addEventListener('focus', async () => { try { await refreshOpenList(); } catch(e){ say('Erro: ' + e.message); } });
$('#open').addEventListener('change', async e => {
  if (!e.target.value) return;
  try { setProject(await (await api('/api/projects/' + encodeURIComponent(e.target.value))).json(), false); }
  catch(err){ say('Erro: ' + err.message); }
  e.target.value = '';
});
async function saveProject(options={}){
  const button = $('#save'); button.disabled = true;
  try {
    const r = await (await api('/api/projects', P)).json();
    const selected = sel, selectedEntity = selEntity, selectedField = selField;
    P = sanitizeProject(r.project);
    sel = Math.min(selected, P.components.length - 1);
    selEntity = Math.min(selectedEntity, P.entities.length - 1);
    selField = selEntity >= 0 ? Math.min(selectedField, P.entities[selEntity].fields.length - 1) : -1;
    if (!options.autosave) { history = [JSON.stringify(P)]; future = []; }
    persist(); sync(); drawEntities(); syncEntitySettings(); drawList(); drawProps(); drawWarnings(r.warnings); setDirty(false); updateHistoryButtons();
    say(options.autosave ? 'Autosave ✓' : 'Projeto salvo ✓');
  } catch(e){ say('Erro: ' + e.message); }
  finally { button.disabled = false; }
}
$('#save').addEventListener('click', () => saveProject());
$('#duplicateProject').addEventListener('click', async () => {
  if (!P.id) return;
  try {
    const r = await (await api('/api/projects/' + encodeURIComponent(P.id) + '/duplicate', {}, 'POST')).json();
    setProject(r.project, false); say('Projeto duplicado ✓');
  } catch(e){ say('Erro: ' + e.message); }
});
$('#deleteProject').addEventListener('click', async () => {
  if (!P.id || !confirm('Excluir este projeto salvo do servidor? O conteúdo continuará aberto como rascunho.')) return;
  try {
    await api('/api/projects/' + encodeURIComponent(P.id), undefined, 'DELETE');
    delete P.id; persist(); setDirty(true); say('Projeto excluído do servidor');
  } catch(e){ say('Erro: ' + e.message); }
});
$('#zip').addEventListener('click', async () => {
  try {
    const r = await api('/api/export', P);
    const m = /filename="?([^";]+)/.exec(r.headers.get('Content-Disposition') || '');
    download(await r.blob(), m ? m[1] : 'app.zip');
  } catch(e){ say('Erro: ' + e.message); }
});
$('#jexp').addEventListener('click', () => download(new Blob([JSON.stringify(P, null, 2)], {type:'application/json'}), (P.name || 'projeto') + '.json'));
$('#jimp').addEventListener('change', async e => {
  try {
    const imported = JSON.parse(await e.target.files[0].text());
    const before = Array.isArray(imported.components) ? imported.components.length : 0;
    const clean = sanitizeProject(imported);
    setProject(clean, true);
    say(before === clean.components.length ? 'Importado ✓' : `Importado; ${before - clean.components.length} componente(s) desconhecido(s) removido(s)`);
  } catch(err){ say('JSON inválido'); }
  e.target.value = '';
});
document.addEventListener('keydown', e => {
  const editing = /INPUT|TEXTAREA|SELECT/.test(document.activeElement?.tagName || '');
  if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'k') { e.preventDefault(); openCommandPalette(); }
  else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') { e.preventDefault(); saveProject(); }
  else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z' && !editing) { e.preventDefault(); undo(); }
  else if ((e.ctrlKey || e.metaKey) && (e.key.toLowerCase() === 'y' || (e.shiftKey && e.key.toLowerCase() === 'z')) && !editing) { e.preventDefault(); redo(); }
  else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'd' && currentSel() >= 0 && !editing) { e.preventDefault(); duplicateComponent(currentSel()); }
});
window.addEventListener('beforeunload', e => { if (dirty && P.id) { e.preventDefault(); e.returnValue = ''; } });


// ---- v10: duplicar selecionado, autosave e paleta de comandos (Ctrl+K)
$('#duplicateSelected').addEventListener('click', () => { if (currentSel() >= 0) duplicateComponent(currentSel()); });

let autosaveTimer = null, autosaving = false;
function autosaveEnabled(){ try { return localStorage.getItem('gerador:autosave') === '1'; } catch(e){ return false; } }
function scheduleAutosave(){
  clearTimeout(autosaveTimer);
  if (!autosaveEnabled() || !P.id) return;  // nunca cria projeto sozinho
  autosaveTimer = setTimeout(async () => {
    if (!dirty || !P.id || autosaving) return;
    autosaving = true;
    try { await saveProject({autosave:true}); } finally { autosaving = false; }
  }, 2500);
}
$('#autosave').checked = autosaveEnabled();
$('#autosave').addEventListener('change', e => {
  try { localStorage.setItem('gerador:autosave', e.target.checked ? '1' : '0'); } catch(err){}
  say(e.target.checked ? (P.id ? 'Autosave ligado' : 'Autosave ligado — vale após o primeiro salvamento') : 'Autosave desligado');
  if (e.target.checked) scheduleAutosave();
});

function commandItems(){
  const actions = [
    {label:'Novo projeto', run:() => $('#newProject').click()},
    {label:'Salvar projeto', run:() => saveProject()},
    {label:'Baixar ZIP + deploy', run:() => $('#zip').click()},
    {label:'Ir para Preview', run:() => document.querySelector('[data-t="prev"]').click()},
    {label:'Ir para Código', run:() => document.querySelector('[data-t="code"]').click()},
    {label:'Ir para Propriedades', run:() => document.querySelector('[data-t="props"]').click()},
    {label:'Duplicar selecionado', run:() => { if (currentSel() >= 0) duplicateComponent(currentSel()); }},
    {label:'Alternar tema claro/escuro', run:() => $('#mode').click()},
    {label:'Modo Formulário', run:() => setMode('form')},
    {label:'Modo Entidades + CRUD', run:() => setMode('entities')},
  ];
  const types = mode === 'entities' ? ENTITY_FIELD_TYPES : Object.keys(T).filter(k => k !== 'relation');
  const components = types.map(k => ({label:'Adicionar: ' + T[k][0], run:() => add(k)}));
  return [...actions, ...components];
}
let commandIndex = 0, commandFiltered = [];
function renderCommandList(){
  const query = ($('#commandInput').value || '').toLowerCase();
  commandFiltered = commandItems().filter(c => c.label.toLowerCase().includes(query));
  commandIndex = Math.min(commandIndex, Math.max(0, commandFiltered.length - 1));
  $('#commandList').innerHTML = commandFiltered.map((c,i) =>
    `<button type="button" role="option" aria-selected="${i===commandIndex}" class="list-group-item list-group-item-action ${i===commandIndex?'active':''}" data-command="${i}">${esc(c.label)}</button>`).join('')
    || '<div class="list-group-item text-body-secondary">Nenhum comando encontrado.</div>';
}
function openCommandPalette(){
  $('#commandPalette').classList.remove('d-none');
  $('#commandInput').value = ''; commandIndex = 0; renderCommandList();
  $('#commandInput').focus();
}
function closeCommandPalette(){ $('#commandPalette').classList.add('d-none'); }
function runCommand(i){
  const item = commandFiltered[i]; if (!item) return;
  closeCommandPalette(); item.run();
}
$('#commandPaletteBtn').addEventListener('click', openCommandPalette);
$('#commandInput').addEventListener('input', () => { commandIndex = 0; renderCommandList(); });
$('#commandInput').addEventListener('keydown', e => {
  if (e.key === 'Escape') closeCommandPalette();
  else if (e.key === 'ArrowDown') { e.preventDefault(); commandIndex = Math.min(commandIndex + 1, commandFiltered.length - 1); renderCommandList(); }
  else if (e.key === 'ArrowUp') { e.preventDefault(); commandIndex = Math.max(commandIndex - 1, 0); renderCommandList(); }
  else if (e.key === 'Enter') { e.preventDefault(); runCommand(commandIndex); }
});
$('#commandList').addEventListener('click', e => {
  const b = e.target.closest('[data-command]'); if (b) runCommand(+b.dataset.command);
});
$('#commandPalette').addEventListener('click', e => { if (e.target.id === 'commandPalette') closeCommandPalette(); });

$('#theme').innerHTML = COLORS.map(c => `<option>${c}</option>`).join('');
selEntity = P.entities.length ? 0 : -1; drawPalette(); sync(); drawEntities(); syncEntitySettings(); drawList(); drawProps(); setDirty(false); updateHistoryButtons(); validate();
loadPresets().then(presets => {
  $('#presets').innerHTML = '<option value="">Modelos prontos…</option>' + Object.keys(presets).map(k => `<option value="${esc(k)}">${esc(presets[k].name || k)}</option>`).join('');
}).catch(() => {});
refreshOpenList().catch(() => {});