const $ = s => document.querySelector(s);
const uid = () => Math.random().toString(36).slice(2, 10);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const COLORS = ['primary','secondary','success','danger','warning','info','light','dark'];
const BASEF = ['label','name','placeholder','help','required','width','autocomplete','minLength','maxLength'];
const MIN = ['label','name','help','required','width'];
const T = {
  text:['Texto','🔤',BASEF], email:['E-mail','✉️',[...BASEF]], tel:['Telefone','☎️',BASEF],
  url:['URL','🔗',BASEF], number:['Número','🔢',[...MIN,'min','max','step']],
  password:['Senha','🔒',[...MIN,'autocomplete','minLength','maxLength']],
  cpf:['CPF','🪪',[...MIN,'placeholder']], cnpj:['CNPJ','🏢',[...MIN,'placeholder']],
  cep:['CEP','📮',[...MIN,'placeholder','autocomplete']],
  money:['Moeda (R$)','💰',[...MIN,'placeholder','min','max']],
  date:['Data','📅',[...MIN,'min','max']], textarea:['Área de texto','📝',[...BASEF,'rows']],
  select:['Lista','▾',[...MIN,'options']], radio:['Opções','◉',[...MIN,'options']],
  checkbox:['Checkbox','☑️',MIN], file:['Arquivo','📎',MIN], hidden:['Oculto','🙈',['name','value']],
  heading:['Título','H',['text','level']], paragraph:['Parágrafo','¶',['text']],
  alert:['Alerta','⚠️',['text','alertClass']], card:['Card','🗂️',['title','text']],
  table:['Tabela','▦',['columns']], image:['Imagem','🖼️',['src','alt']],
  divider:['Divisor','—',[]], button:['Botão','🔘',['text','btnType','btnClass']],
  navigator:['Navegador Delphi','🧭',['text','entity','showCrud','showPosition']],
  dashboard:['Dashboard','📊',['text']],
  relation:['Relacionamento','🔗',['label','name','required','width','relationEntity','onDelete']],
  m2m:['Muitos-para-muitos','🔀',['label','name','help','required','width','relationEntity','showInList']]
};
const ENTITY_FIELD_TYPES = ['text','email','tel','url','number','date','textarea','select','radio','checkbox','file','password','cpf','cnpj','cep','money','relation','m2m'];
const AUTOCOMPLETE = ['', 'name','given-name','family-name','email','tel','username','current-password','new-password','street-address','address-level2','postal-code','organization','bday','off'];
const ED = {required:'bool', width:['full','half'], options:'area', rows:'num', level:['1','2','3','4','5','6'],
  alertClass:COLORS, btnClass:COLORS, btnType:['submit','button','reset'], autocomplete:AUTOCOMPLETE,
  minLength:'num', maxLength:'num', step:'text', unique:'bool', showInList:'bool',
  onDelete:['restrict','cascade','set_null'], showCrud:'bool', showPosition:'bool'};
const LB = {label:'Rótulo',name:'Nome (identificador)',placeholder:'Placeholder',help:'Texto de ajuda',required:'Obrigatório',
  width:'Largura',options:'Opções (uma por linha)',rows:'Linhas',text:'Texto',value:'Valor',level:'Nível',alertClass:'Cor',
  btnClass:'Cor',btnType:'Tipo',title:'Título',columns:'Colunas (vírgula)',src:'URL da imagem',alt:'Texto alternativo',
  autocomplete:'Autocomplete do navegador',minLength:'Tamanho mínimo',maxLength:'Tamanho máximo',min:'Valor mínimo',max:'Valor máximo',step:'Passo (step)',
  unique:'Único (unique)',showInList:'Mostrar na listagem',relationEntity:'Entidade relacionada',onDelete:'Ao excluir o registro pai',entity:'Entidade do navegador',showCrud:'Mostrar botões de CRUD',showPosition:'Mostrar posição/total'};
const DEF = {heading:{text:'Título',level:'2'}, paragraph:{text:'Texto do parágrafo'}, alert:{text:'Aviso',alertClass:'info'},
  card:{title:'Card',text:'Conteúdo'}, table:{columns:'Coluna A, Coluna B'}, button:{text:'Enviar',btnType:'submit',btnClass:'primary'},
  select:{options:'Opção 1\nOpção 2'}, radio:{options:'Opção 1\nOpção 2'}, email:{autocomplete:'email'},
  tel:{autocomplete:'tel',placeholder:'(16) 99999-9999'}, url:{placeholder:'https://exemplo.com'},
  password:{autocomplete:'new-password',minLength:8}, number:{step:'any'},
  relation:{onDelete:'restrict',width:'half'}, m2m:{width:'full',showInList:true},
  cpf:{placeholder:'000.000.000-00',width:'half'}, cnpj:{placeholder:'00.000.000/0000-00',width:'half'},
  cep:{placeholder:'00000-000',autocomplete:'postal-code',width:'half'},
  money:{placeholder:'R$ 0,00',min:0,width:'half'}, navigator:{text:'Navegador de registros',entity:'',showCrud:true,showPosition:true}, dashboard:{text:'Dashboard'}};

function sanitizeProject(input){
  const source = input && typeof input === 'object' ? input : {};
  const components = Array.isArray(source.components)
    ? source.components.filter(c => c && typeof c === 'object' && T[c.type] && c.type !== 'relation').map(c => ({...c}))
    : [];
  const entities = Array.isArray(source.entities)
    ? source.entities.filter(e => e && typeof e === 'object').map(e => ({
        name: String(e.name || 'entidade'), label: String(e.label || e.name || 'Entidade'),
        displayField: String(e.displayField || ''), showNavigator: e.showNavigator !== false, uniqueTogether: Array.isArray(e.uniqueTogether) ? e.uniqueTogether.map(String) : [],
        fields: Array.isArray(e.fields)
          ? e.fields.filter(f => f && typeof f === 'object' && ENTITY_FIELD_TYPES.includes(f.type)).map(f => ({...f}))
          : []
      }))
    : [];
  return {id: typeof source.id === 'string' ? source.id : undefined,
    name: String(source.name || 'Meu App'), theme: COLORS.includes(source.theme) ? source.theme : 'primary',
    sqlite: source.sqlite !== false || entities.length > 0, components, entities};
}
function loadDraft(){ try { const raw = localStorage.getItem('gerador:draft'); return raw ? sanitizeProject(JSON.parse(raw)) : null; } catch(e){ return null; } }
let P = loadDraft() || {name:'Meu App', theme:'primary', sqlite:true, components:[], entities:[]};
let sel = -1, selEntity = -1, selField = -1, mode = 'form', drag = null, tab = 'props', timer = null, validateTimer = null, historyTimer = null;
let history = [JSON.stringify(P)], future = [], dirty = false;
let refreshController = null, validateController = null, presetsCache = null;

function persist(){ try { localStorage.setItem('gerador:draft', JSON.stringify(P)); } catch(e){} }
function say(t){ $('#msg').textContent = t; setTimeout(() => { if ($('#msg').textContent === t) $('#msg').textContent = ''; }, 3000); }
function setDirty(value){
  dirty = value;
  $('#saveState').textContent = dirty ? '● Alterações não salvas (rascunho guardado neste navegador)' : (P.id ? '✓ Projeto salvo' : 'Rascunho local — ainda não salvo no servidor');
  $('#deleteProject').disabled = !P.id;
  $('#duplicateProject').disabled = !P.id;
  if (dirty && typeof scheduleAutosave === 'function') scheduleAutosave();
}
function updateHistoryButtons(){ $('#undo').disabled = history.length <= 1; $('#redo').disabled = !future.length; }
function recordHistory(){
  const snapshot = JSON.stringify(P);
  if (history[history.length - 1] !== snapshot) {
    history.push(snapshot);
    if (history.length > 60) history.shift();
    future = [];
  }
  updateHistoryButtons();
}
function scheduleHistory(){ clearTimeout(historyTimer); historyTimer = setTimeout(recordHistory, 700); }
function restore(snapshot){
  P = sanitizeProject(JSON.parse(snapshot));
  sel = Math.min(sel, P.components.length - 1);
  selEntity = Math.min(selEntity, P.entities.length - 1);
  selField = selEntity >= 0 ? Math.min(selField, P.entities[selEntity].fields.length - 1) : -1;
  persist(); sync(); drawList(); drawProps(); schedule(); setDirty(true); updateHistoryButtons();
}
function undo(){ clearTimeout(historyTimer); if (history.length <= 1) return; future.push(history.pop()); restore(history[history.length - 1]); }
function redo(){ clearTimeout(historyTimer); if (!future.length) return; const next = future.pop(); history.push(next); restore(next); }

async function api(url, body, method, signal, retried=false){
  const headers = {};
  const token = sessionStorage.getItem('gerador:token');
  if (token) headers['X-Generator-Token'] = token;
  const options = {method: method || (body === undefined ? 'GET' : 'POST'), headers, signal};
  if (body !== undefined) { headers['Content-Type'] = 'application/json'; options.body = JSON.stringify(body); }
  const r = await fetch(url, options);
  if (r.status === 401 && !retried) {
    const supplied = prompt('Este gerador pede um token (GENERATOR_TOKEN). Informe o token:');
    if (supplied) { sessionStorage.setItem('gerador:token', supplied); return api(url, body, method, signal, true); }
  }
  if (!r.ok) {
    let message = '';
    try { message = (await r.json()).error || ''; } catch(e) { message = ''; }
    throw new Error(message || ('HTTP ' + r.status));
  }
  return r;
}

function currentEntity(){ return mode === 'entities' ? P.entities[selEntity] : null; }
function currentItems(){
  const entity = currentEntity();
  return entity ? entity.fields : P.components;
}
function currentSel(){ return mode === 'entities' ? selField : sel; }
function setCurrentSel(value){ if (mode === 'entities') selField = value; else sel = value; }
function uniqueName(base, items=currentItems()){
  const clean = String(base || 'campo').toLowerCase().normalize('NFD').replace(/[\u0300-\u036f]/g,'').replace(/[^a-z0-9_]+/g,'_').replace(/^_+|_+$/g,'') || 'campo';
  const used = new Set(items.map(c => c.name).filter(Boolean));
  if (!used.has(clean)) return clean;
  let i = 2; while (used.has(clean + '_' + i)) i++;
  return clean + '_' + i;
}
function add(type, at){
  if (mode === 'entities' && !currentEntity()) { say('Crie ou selecione uma entidade primeiro'); return; }
  const c = {type, ...(DEF[type] || {})}, fields = T[type][2];
  if (fields.includes('label')) c.label = T[type][0];
  if (fields.includes('name')) c.name = uniqueName(type === 'relation' ? 'relacionamento_id' : type);
  if (type === 'navigator') c.entity = (P.entities[0] || {}).name || '';
  if (mode === 'entities') {
    c.unique = false;
    c.showInList = !['password','textarea','file'].includes(type);
    if (type === 'relation' || type === 'm2m') c.relationEntity = (P.entities.find((e,i) => i !== selEntity) || P.entities[0] || {}).name || '';
  }
  const items = currentItems();
  if (at == null) items.push(c); else items.splice(at, 0, c);
  setCurrentSel(at == null ? items.length - 1 : at);
  changed(true);
}
function changed(immediateHistory=false){
  persist(); setDirty(true); drawEntities(); drawList(); drawProps(); schedule();
  if (immediateHistory) recordHistory(); else scheduleHistory();
}
function move(i, delta){
  const items = currentItems(), to = i + delta;
  if (to < 0 || to >= items.length) return;
  const [c] = items.splice(i, 1);
  items.splice(to, 0, c); setCurrentSel(to); changed(true);
}
function duplicateComponent(i){
  const items = currentItems(), copy = {...items[i]};
  if (copy.name) copy.name = uniqueName(copy.name, items);
  items.splice(i + 1, 0, copy); setCurrentSel(i + 1); changed(true);
}
function removeComponent(i){
  const items = currentItems();
  items.splice(i, 1);
  setCurrentSel(Math.min(currentSel(), items.length - 1));
  changed(true);
}
function setMode(next){
  mode = next;
  $('#formEditor').classList.toggle('d-none', mode !== 'form');
  $('#entityEditor').classList.toggle('d-none', mode !== 'entities');
  $('#modeForm').className = 'btn ' + (mode === 'form' ? 'btn-primary' : 'btn-outline-primary');
  $('#modeEntities').className = 'btn ' + (mode === 'entities' ? 'btn-primary' : 'btn-outline-primary');
  $('#listTitle').textContent = mode === 'entities' ? 'Campos da entidade' : 'Componentes';
  if (mode === 'entities' && selEntity < 0 && P.entities.length) selEntity = 0;
  drawEntities(); syncEntitySettings(); drawList(); drawProps();
}
