# gerador.py — Gerador visual de apps Flask + Bootstrap (v10)
#
# Novidades da v10:
#   - Interface modular vanilla: static/builder.css + static/js/*.js,
#     Bootstrap 5.3.2 local/offline, duplicar selecionado (Ctrl+D),
#     painel sticky, paleta de comandos Ctrl+K e autosave opcional.
# Base da v9:
#   - Deploy assistido do app gerado: Dockerfile, render.yaml, Procfile,
#     docker-compose, DATA_DIR persistente, /health e produção fail-closed.
# Base da v8:
#   - Dashboard com gráficos no app gerado (/dashboard + /dashboard.json),
#     KPIs, série temporal, distribuições e totais, sem biblioteca externa.
# Base da v7:
#   - Muitos-para-muitos assistido: campo M2M com tabela de junção automática
#     e assistente que cria entidade de junção com campos extras.
# Base da v6:
#   - Componente Navegador estilo Delphi (DBNavigator) com movimentação
#     primeiro/anterior/próximo/último, posição/total e CRUD embutido.
# Base da v5:
#   - Campos pt-BR CPF, CNPJ (numérico e alfanumérico), CEP e moeda (R$),
#     com máscara no navegador, validação no servidor e armazenamento canônico.
# Base da v4:
#   - Entidades relacionais com CRUD completo no app gerado: tabelas SQLite,
#     chaves estrangeiras, unique, busca, ordenação, paginação, detalhe e CSV.
#   - Construtor com editor de entidades/campos/relacionamentos.
# Base da v3:
#   - Projeto canônico validado no servidor, com avisos acionáveis para a interface.
#   - CRUD completo (duplicar/excluir com 404 real), health check e token opcional.
#   - App gerado com CSRF, área de envios protegida, senha com hash e mascarada,
#     validação server-side por tipo/limites, paginação/busca e headers de segurança.
#   - Mantém as proteções da v2 contra injeção de código e SSTI nos templates.
import io
import json
import os
import re
import secrets
import sqlite3
import unicodedata
import uuid
import zipfile
from contextlib import closing
from html import escape
from urllib.parse import urlparse

from flask import Flask, abort, jsonify, request, send_file
from jinja2 import DictLoader
from jinja2.sandbox import SandboxedEnvironment

BASE = os.path.dirname(os.path.abspath(__file__))
DB = os.environ.get("GENERATOR_DB") or os.path.join(BASE, "generator.db")
GENERATOR_TOKEN = os.environ.get("GENERATOR_TOKEN", "")
VERSION = "10.0.0"

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024  # projetos são só JSON

# =====================================================================
#  Constantes / validação
# =====================================================================
DATA_TYPES = {"text", "email", "tel", "url", "password", "number", "date",
              "textarea", "select", "checkbox", "radio", "file", "hidden",
              "cpf", "cnpj", "cep", "money"}
MASK_TYPES = {"cpf", "cnpj", "cep", "money"}
LAYOUT_TYPES = {"button", "heading", "paragraph", "divider", "alert", "card",
                "table", "image", "navigator", "dashboard"}
COMPONENT_TYPES = DATA_TYPES | LAYOUT_TYPES
ENTITY_FIELD_TYPES = (DATA_TYPES - {"hidden"}) | {"relation", "m2m"}
ON_DELETE = {"restrict", "cascade", "set_null"}
RESERVED_NAMES = {"id", "created_at", "updated_at", "submissions", "sqlite_sequence"}
AUTOCOMPLETE = {"", "name", "given-name", "family-name", "email", "tel",
                "username", "current-password", "new-password", "street-address",
                "address-level2", "postal-code", "organization", "bday", "off"}
BS_COLORS = {"primary", "secondary", "success", "danger", "warning",
             "info", "light", "dark"}
BTN_TYPES = {"submit", "button", "reset"}
MAX_COMPONENTS = 200
MAX_ENTITIES = 30
MAX_ENTITY_FIELDS = 60
MAX_OPTIONS = 50
TEXT_LIMITS = {"label": 120, "placeholder": 160, "help": 300, "text": 2000,
               "title": 160, "value": 500, "alt": 200, "src": 1000,
               "columns": 500, "options": 6000}
COMPONENT_KEYS = {"type", "label", "name", "placeholder", "help", "required",
                  "width", "options", "rows", "text", "value", "level",
                  "alertClass", "btnClass", "btnType", "title", "columns",
                  "src", "alt", "min", "max", "step", "minLength",
                  "maxLength", "autocomplete", "relationEntity", "onDelete",
                  "unique", "showInList", "entity", "showCrud", "showPosition"}


def esc(value):
    """Escapa HTML e neutraliza sintaxe Jinja ({{ }}, {% %}, {# #})."""
    s = escape("" if value is None else str(value), quote=True)
    return s.replace("{", "&#123;").replace("}", "&#125;")


def jlit(value):
    """Literal de string seguro para usar DENTRO de uma expressão Jinja."""
    return (json.dumps(str(value))
            .replace("{", "\\u007b").replace("}", "\\u007d"))


def pick(value, allowed, default):
    return value if value in allowed else default


def to_int(value, lo, hi, default):
    try:
        return max(lo, min(hi, int(value)))
    except (TypeError, ValueError):
        return default


def clean_text(value, limit):
    return str(value or "").replace("\x00", "")[:limit]


def options_of(c):
    out, seen = [], set()
    for raw in str(c.get("options") or "").split("\n"):
        option = clean_text(raw.strip(), 120)
        if option and option not in seen:
            out.append(option)
            seen.add(option)
        if len(out) >= MAX_OPTIONS:
            break
    return out


def safe_name(raw, fallback):
    text = unicodedata.normalize("NFKD", str(raw or ""))
    text = text.encode("ascii", "ignore").decode("ascii")
    n = re.sub(r"[^a-z0-9_]+", "_", text.strip().lower()).strip("_")
    if not n:
        n = fallback
    if n and n[0].isdigit():
        n = "campo_" + n
    return n[:40]


def safe_image_url(value):
    url = clean_text(value, TEXT_LIMITS["src"]).strip()
    if not url:
        return ""
    if url.startswith(("/", "./", "../")) and not url.startswith("//"):
        return url
    parsed = urlparse(url)
    return url if parsed.scheme in {"http", "https"} and parsed.netloc else ""


def _number_text(value):
    text = str("" if value is None else value).strip().replace(",", ".")
    if not text:
        return ""
    try:
        number = float(text)
    except ValueError:
        return ""
    return str(int(number)) if number.is_integer() else str(number)


def _date_text(value):
    text = str(value or "").strip()
    return text if re.fullmatch(r"\d{4}-\d{2}-\d{2}", text) else ""


def normalize(comps, warnings=None, allow_relation=False):
    """Retorna somente componentes conhecidos, limitados e com nomes únicos."""
    warnings = warnings if warnings is not None else []
    out, seen = [], set()
    if not isinstance(comps, list):
        if comps is not None:
            warnings.append("A lista de componentes era inválida e foi ignorada.")
        return out
    limit = MAX_ENTITY_FIELDS if allow_relation else MAX_COMPONENTS
    if len(comps) > limit:
        warnings.append(f"Foram mantidos apenas os {limit} primeiros itens.")
    for i, raw in enumerate(comps[:limit]):
        if not isinstance(raw, dict):
            warnings.append(f"Componente {i + 1} inválido foi removido.")
            continue
        ctype = raw.get("type")
        allowed = ENTITY_FIELD_TYPES if allow_relation else COMPONENT_TYPES
        if ctype not in allowed:
            warnings.append(f"Componente desconhecido «{clean_text(ctype, 40)}» foi removido.")
            continue
        c = {k: raw[k] for k in COMPONENT_KEYS if k in raw}
        c["type"] = ctype
        for key, limit in TEXT_LIMITS.items():
            if key in c:
                c[key] = clean_text(c[key], limit)
        if ctype in DATA_TYPES or (allow_relation and ctype in {"relation", "m2m"}):
            requested = str(c.get("name") or "")
            base = safe_name(requested or c.get("label"), f"campo{i + 1}")
            n, k = base, 2
            while n in seen:
                n, k = f"{base}_{k}", k + 1
            if requested and requested != n:
                warnings.append(f"Nome «{clean_text(requested, 60)}» ajustado para «{n}».")
            seen.add(n)
            c["name"] = n
            c["label"] = clean_text(c.get("label") or n, TEXT_LIMITS["label"])
            c["required"] = bool(c.get("required"))
            c["unique"] = bool(c.get("unique"))
            c["showInList"] = bool(c.get("showInList", ctype not in {"password", "textarea", "file"}))
            if ctype in {"relation", "m2m"}:
                c["relationEntity"] = safe_name(c.get("relationEntity"), "")
                c["onDelete"] = pick(c.get("onDelete"), ON_DELETE, "restrict")
                if ctype == "m2m":
                    c["onDelete"] = "cascade"
            c["width"] = pick(c.get("width"), {"full", "half"}, "full")
            c["autocomplete"] = pick(c.get("autocomplete"), AUTOCOMPLETE, "")
            c["minLength"] = to_int(c.get("minLength"), 0, 10000, 0)
            c["maxLength"] = to_int(c.get("maxLength"), 0, 100000, 0)
            if c["maxLength"] and c["minLength"] > c["maxLength"]:
                c["minLength"], c["maxLength"] = c["maxLength"], c["minLength"]
                warnings.append(f"Limites de tamanho de «{c['label']}» foram invertidos para ficar válidos.")
            if ctype in {"number", "money"}:
                c["min"] = _number_text(c.get("min"))
                c["max"] = _number_text(c.get("max"))
                c["step"] = _number_text(c.get("step")) or "any"
            elif ctype == "date":
                c["min"] = _date_text(c.get("min"))
                c["max"] = _date_text(c.get("max"))
            else:
                c.pop("min", None); c.pop("max", None); c.pop("step", None)
            if ctype in {"select", "radio"}:
                opts = options_of(c)
                c["options"] = "\n".join(opts)
                if not opts:
                    warnings.append(f"«{c['label']}» não tem opções.")
            if ctype == "textarea":
                c["rows"] = to_int(c.get("rows"), 1, 30, 3)
            if ctype == "password":
                warnings.append(f"«{c['label']}» será salva somente como hash e mascarada nas listagens.")
        elif ctype == "dashboard":
            c["text"] = clean_text(c.get("text") or "Dashboard", 80)
        elif ctype == "navigator":
            c["entity"] = safe_name(c.get("entity"), "")
            c["showCrud"] = bool(c.get("showCrud", True))
            c["showPosition"] = bool(c.get("showPosition", True))
            c["text"] = clean_text(c.get("text") or "", 80)
        elif ctype == "button":
            c["btnType"] = pick(c.get("btnType"), BTN_TYPES, "submit")
            c["btnClass"] = pick(c.get("btnClass"), BS_COLORS, "primary")
            c["text"] = clean_text(c.get("text") or "Enviar", 80)
        elif ctype == "heading":
            c["level"] = to_int(c.get("level"), 1, 6, 2)
        elif ctype == "alert":
            c["alertClass"] = pick(c.get("alertClass"), BS_COLORS, "info")
        elif ctype == "image":
            original = c.get("src", "")
            c["src"] = safe_image_url(original)
            if original and not c["src"]:
                warnings.append("URL de imagem insegura ou inválida foi removida.")
        elif ctype == "table":
            cols = [x.strip()[:80] for x in str(c.get("columns") or "").split(",") if x.strip()][:20]
            c["columns"] = ", ".join(cols)
            if not cols:
                warnings.append("Tabela sem colunas.")
        out.append(c)
    return out


def validate_entities(raw_entities, warnings):
    """Canonicaliza entidades, campos e relacionamentos muitos-para-um."""
    if raw_entities is None:
        return []
    if not isinstance(raw_entities, list):
        warnings.append("A lista de entidades era inválida e foi ignorada.")
        return []
    if len(raw_entities) > MAX_ENTITIES:
        warnings.append(f"Foram mantidas apenas as {MAX_ENTITIES} primeiras entidades.")
    entities, seen = [], set()
    for i, raw in enumerate(raw_entities[:MAX_ENTITIES]):
        if not isinstance(raw, dict):
            warnings.append(f"Entidade {i + 1} inválida foi removida.")
            continue
        requested = str(raw.get("name") or "")
        base = safe_name(requested or raw.get("label"), f"entidade{i + 1}")
        if base in RESERVED_NAMES:
            base = base + "_entidade"
        name, k = base, 2
        while name in seen:
            name, k = f"{base}_{k}", k + 1
        if requested and requested != name:
            warnings.append(f"Nome da entidade «{clean_text(requested, 60)}» ajustado para «{name}».")
        seen.add(name)
        fields = normalize(raw.get("fields"), warnings, allow_relation=True)
        field_names = set()
        for field in fields:
            if field["name"] in RESERVED_NAMES:
                old = field["name"]
                field["name"] = old + "_campo"
                warnings.append(f"Campo reservado «{old}» renomeado para «{field['name']}».")
            if field["name"] in field_names:
                suffix = 2
                while f"{field['name']}_{suffix}" in field_names:
                    suffix += 1
                field["name"] = f"{field['name']}_{suffix}"
            field_names.add(field["name"])
            if field.get("unique") and field["type"] in {"file", "password", "checkbox", "textarea", "m2m"}:
                field["unique"] = False
                warnings.append(f"Unique removido de «{field['label']}»: não se aplica a este tipo.")
        label = clean_text(raw.get("label") or name, 80).strip() or name
        display = safe_name(raw.get("displayField"), "")
        if display not in field_names:
            display = next((f["name"] for f in fields
                            if f["type"] in {"text", "email", "tel", "url", "select", "radio"}),
                           fields[0]["name"] if fields else "")
        if not fields:
            warnings.append(f"Entidade «{label}» ainda não tem campos.")
        field_names = {f["name"] for f in fields}
        unique_together = [safe_name(x, "") for x in raw.get("uniqueTogether", [])
                           if safe_name(x, "") in field_names]
        entities.append({"name": name, "label": label, "displayField": display,
                         "showNavigator": bool(raw.get("showNavigator", True)),
                         "uniqueTogether": unique_together[:4],
                         "fields": fields})
    names = {e["name"] for e in entities}
    for entity in entities:
        for field in entity["fields"]:
            if field["type"] not in {"relation", "m2m"}:
                continue
            if field.get("relationEntity") not in names:
                warnings.append(
                    f"Relacionamento «{field['label']}» de «{entity['label']}» aponta para entidade inexistente.")
                field["relationEntity"] = ""
            if field.get("required") and field.get("onDelete") == "set_null":
                field["onDelete"] = "restrict"
                warnings.append(
                    f"«{field['label']}» é obrigatório: ON DELETE ajustado de set_null para restrict.")
    return entities


def validate_project(project):
    """Canonicaliza o projeto e devolve (projeto, avisos)."""
    if not isinstance(project, dict):
        abort(400, "Projeto inválido")
    warnings = []
    components = normalize(project.get("components"), warnings)
    entities = validate_entities(project.get("entities"), warnings)
    name = clean_text(project.get("name") or "Meu App", 80).strip() or "Meu App"
    use_sqlite = bool(project.get("sqlite", True)) or bool(entities)
    if entities and not project.get("sqlite", True):
        warnings.append("SQLite foi ativado porque entidades relacionais precisam de banco.")
    canonical = {
        "schemaVersion": 10,
        "name": name,
        "theme": pick(project.get("theme"), BS_COLORS, "primary"),
        "sqlite": use_sqlite,
        "components": components,
        "entities": entities,
    }
    pid = str(project.get("id") or "")
    if pid:
        if not re.fullmatch(r"[A-Za-z0-9_-]{8,64}", pid):
            abort(400, "ID de projeto inválido")
        canonical["id"] = pid
    entity_names = {e["name"] for e in entities}
    for entity in entities:
        for field in entity["fields"]:
            if field["type"] == "m2m":
                junction = f"{entity['name']}_{field['name']}"
                if junction in entity_names:
                    old = field["name"]
                    field["name"] = unique_name(old + "_rel", {f["name"] for f in entity["fields"]})
                    warnings.append(
                        f"«{entity['label']}»: campo M2M «{old}» renomeado para "
                        f"«{field['name']}» para não colidir com a tabela de junção.")
    for component in components:
        if component["type"] == "navigator" and component.get("entity") not in entity_names:
            warnings.append("Navegador Delphi sem entidade válida: escolha uma entidade nas propriedades.")
            component["entity"] = ""
    has_form_fields = any(c["type"] in DATA_TYPES for c in components)
    if not has_form_fields and not entities:
        warnings.append("O formulário ainda não tem campos de dados.")
    if has_form_fields and not any(c["type"] == "button" and c.get("btnType") == "submit" for c in components):
        warnings.append("Sem botão de envio: um botão «Enviar» será incluído automaticamente.")
    # Avisos repetidos (ex.: vários campos senha) não ajudam na interface.
    return canonical, list(dict.fromkeys(warnings))


# =====================================================================
#  Banco do gerador
# =====================================================================
def db():
    parent = os.path.dirname(os.path.abspath(DB))
    os.makedirs(parent, exist_ok=True)
    con = sqlite3.connect(DB, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=10000")
    con.execute("PRAGMA synchronous=NORMAL")
    return con


def init_db():
    with closing(db()) as con:
        con.executescript("""
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                data TEXT NOT NULL,
                created_at TEXT DEFAULT CURRENT_TIMESTAMP,
                updated_at TEXT DEFAULT CURRENT_TIMESTAMP
            );
        """)
        columns = {row[1] for row in con.execute("PRAGMA table_info(projects)")}
        if "created_at" not in columns:
            con.execute("ALTER TABLE projects ADD COLUMN created_at TEXT")
            con.execute("UPDATE projects SET created_at = updated_at WHERE created_at IS NULL")
        con.commit()


# =====================================================================
#  Geradores de código
# =====================================================================
def _ind(text, n):
    pad = " " * n
    return "\n".join(pad + ln if ln.strip() else ln for ln in text.split("\n"))


def render_jinja_field(c):
    t = c.get("type", "")
    name = c.get("name", "")
    fid = f"fld_{name}"
    label = esc(c.get("label", ""))
    ph = esc(c.get("placeholder", ""))
    help_t = esc(c.get("help", ""))
    req = " required" if c.get("required") else ""
    star = ' <span class="text-danger">*</span>' if c.get("required") else ""
    help_id = f"{fid}_help"
    error_id = f"{fid}_error"
    help_html = f'<div class="form-text" id="{help_id}">{help_t}</div>' if help_t else ""
    described = " ".join(x for x in [help_id if help_t else "", error_id] if x)
    described_attr = f' aria-describedby="{described}"' if described else ""
    invalid_class = "{{ ' is-invalid' if errors.get('%s') else '' }}" % name
    invalid_attr = "{{ ' aria-invalid=\"true\"' if errors.get('%s') else '' }}" % name
    error_html = ("{%% if errors.get('%s') %%}<div class=\"invalid-feedback d-block\" id=\"%s\">"
                  "{{ errors['%s'] }}</div>{%% endif %%}") % (name, error_id, name)
    val = "{{ form.get('%s', '') }}" % name
    autocomplete = esc(c.get("autocomplete", ""))
    autocomplete_attr = f' autocomplete="{autocomplete}"' if autocomplete else ""
    min_len = to_int(c.get("minLength"), 0, 10000, 0)
    max_len = to_int(c.get("maxLength"), 0, 100000, 0)
    length_attrs = (f' minlength="{min_len}"' if min_len else "") + (f' maxlength="{max_len}"' if max_len else "")

    if t in MASK_TYPES:
        placeholders = {"cpf": "000.000.000-00", "cnpj": "00.000.000/0000-00",
                        "cep": "00000-000", "money": "R$ 0,00"}
        max_lengths = {"cpf": 14, "cnpj": 18, "cep": 9, "money": 24}
        inputmode = "text" if t == "cnpj" else "numeric"
        return f"""<div class="mb-3">
  <label class="form-label" for="{fid}">{label}{star}</label>
  <input type="text" class="form-control{invalid_class}" id="{fid}" name="{name}" placeholder="{ph or placeholders[t]}" value="{val}" data-mask="{t}" inputmode="{inputmode}" maxlength="{max_lengths[t]}"{autocomplete_attr}{described_attr}{invalid_attr}{req}>
  {error_html}
  {help_html}
</div>"""

    if t in ("text", "email", "tel", "url", "number", "date", "password"):
        value_attr = "" if t == "password" else f' value="{val}"'
        step = f' step="{esc(c.get("step") or "any")}"' if t == "number" else ""
        limits = ""
        if t in ("number", "date"):
            if c.get("min"):
                limits += f' min="{esc(c["min"])}"'
            if c.get("max"):
                limits += f' max="{esc(c["max"])}"'
        inputmode = {"email": "email", "tel": "tel", "url": "url", "number": "decimal"}.get(t, "")
        inputmode_attr = f' inputmode="{inputmode}"' if inputmode else ""
        return f'''<div class="mb-3">
  <label class="form-label" for="{fid}">{label}{star}</label>
  <input type="{t}" class="form-control{invalid_class}" id="{fid}" name="{name}" placeholder="{ph}"{value_attr}{step}{limits}{length_attrs}{autocomplete_attr}{inputmode_attr}{described_attr}{invalid_attr}{req}>
  {error_html}
  {help_html}
</div>'''

    if t == "textarea":
        rows = to_int(c.get("rows"), 1, 30, 3)
        return f'''<div class="mb-3">
  <label class="form-label" for="{fid}">{label}{star}</label>
  <textarea class="form-control{invalid_class}" id="{fid}" name="{name}" rows="{rows}" placeholder="{ph}"{length_attrs}{described_attr}{invalid_attr}{req}>{val}</textarea>
  {error_html}
  {help_html}
</div>'''

    if t == "select":
        lines = []
        for o in options_of(c):
            sel = "{{ ' selected' if form.get('%s') == %s else '' }}" % (name, jlit(o))
            lines.append(f'    <option value="{esc(o)}"{sel}>{esc(o)}</option>')
        return f'''<div class="mb-3">
  <label class="form-label" for="{fid}">{label}{star}</label>
  <select class="form-select{invalid_class}" id="{fid}" name="{name}"{described_attr}{invalid_attr}{req}>
    <option value="">— escolha —</option>
{chr(10).join(lines)}
  </select>
  {error_html}
  {help_html}
</div>'''

    if t == "checkbox":
        chk = "{{ 'checked' if form.get('%s') else '' }}" % name
        return f'''<div class="mb-3">
  <div class="form-check">
    <input class="form-check-input{invalid_class}" type="checkbox" name="{name}" id="{fid}" value="on" {chk}{described_attr}{invalid_attr}{req}>
    <label class="form-check-label" for="{fid}">{label}{star}</label>
  </div>
  {error_html}
  {help_html}
</div>'''

    if t == "radio":
        radios = []
        for i, o in enumerate(options_of(c)):
            rid = f"rad_{name}_{i}"
            chk = "{{ 'checked' if form.get('%s') == %s else '' }}" % (name, jlit(o))
            radios.append(f'''  <div class="form-check">
    <input class="form-check-input{invalid_class}" type="radio" name="{name}" id="{rid}" value="{esc(o)}" {chk}{described_attr}{invalid_attr}{req}>
    <label class="form-check-label" for="{rid}">{esc(o)}</label>
  </div>''')
        return f'''<fieldset class="mb-3">
  <legend class="form-label">{label}{star}</legend>
{chr(10).join(radios)}
  {error_html}
  {help_html}
</fieldset>'''

    if t == "file":
        return f'''<div class="mb-3">
  <label class="form-label" for="{fid}">{label}{star}</label>
  <input type="file" class="form-control{invalid_class}" id="{fid}" name="{name}" accept=".png,.jpg,.jpeg,.gif,.pdf,.txt,.csv,.doc,.docx,.xls,.xlsx"{described_attr}{invalid_attr}{req}>
  {error_html}
  {help_html}
</div>'''

    if t == "hidden":
        return f'<input type="hidden" name="{name}" value="{esc(c.get("value", ""))}">'

    if t == "dashboard":
        title = esc(c.get("text") or "Dashboard")
        return f"""<div class="card mb-3"><div class="card-body">
  <div class="d-flex flex-wrap justify-content-between align-items-center gap-2">
    <div><div class="fw-semibold">{title}</div>
    <div class="small text-body-secondary">{{{{ dashboard_counts.records }}}} registro(s) · {{{{ dashboard_counts.submissions }}}} envio(s) · {{{{ dashboard_counts.today }}}} hoje</div></div>
    <a class="btn btn-sm btn-primary" href="{{{{ url_for('dashboard') }}}}">Abrir dashboard</a>
  </div>
</div></div>"""

    if t == "navigator":
        entity = safe_name(c.get("entity"), "")
        title = esc(c.get("text") or "")
        show_crud = "true" if c.get("showCrud", True) else "false"
        show_position = "true" if c.get("showPosition", True) else "false"
        return f"""{{% set nav = navigators.get({jlit(entity)}, {{}}) %}}
<div class="card mb-3"><div class="card-body py-2">
  {{% if {jlit(title)} %}}<div class="small fw-semibold mb-2">{title}</div>{{% endif %}}
  <div class="d-flex flex-wrap align-items-center gap-1" role="toolbar" aria-label="Navegador de registros">
    <a class="btn btn-sm btn-outline-secondary {{% if not nav.first_id %}}disabled{{% endif %}}" data-nav="first" title="Primeiro" aria-label="Primeiro" href="{{{{ url_for('entity_detail', entity_name={jlit(entity)}, record_id=nav.first_id) if nav.first_id else '#' }}}}">|◀</a>
    <a class="btn btn-sm btn-outline-secondary {{% if not nav.prev_id %}}disabled{{% endif %}}" data-nav="prev" title="Anterior" aria-label="Anterior" href="{{{{ url_for('entity_detail', entity_name={jlit(entity)}, record_id=nav.prev_id) if nav.prev_id else '#' }}}}">◀</a>
    {{% if {show_position} %}}<span class="badge text-bg-secondary px-3 py-2">{{{{ nav.position or 0 }}}} / {{{{ nav.total or 0 }}}}</span>{{% endif %}}
    <a class="btn btn-sm btn-outline-secondary {{% if not nav.next_id %}}disabled{{% endif %}}" data-nav="next" title="Próximo" aria-label="Próximo" href="{{{{ url_for('entity_detail', entity_name={jlit(entity)}, record_id=nav.next_id) if nav.next_id else '#' }}}}">▶</a>
    <a class="btn btn-sm btn-outline-secondary {{% if not nav.last_id %}}disabled{{% endif %}}" data-nav="last" title="Último" aria-label="Último" href="{{{{ url_for('entity_detail', entity_name={jlit(entity)}, record_id=nav.last_id) if nav.last_id else '#' }}}}">▶|</a>
    {{% if {show_crud} %}}
    <span class="vr mx-1"></span>
    <a class="btn btn-sm btn-outline-success" title="Novo" href="{{{{ url_for('entity_new', entity_name={jlit(entity)}) }}}}">＋ Novo</a>
    <a class="btn btn-sm btn-outline-primary {{% if not nav.first_id %}}disabled{{% endif %}}" title="Editar primeiro registro" href="{{{{ url_for('entity_edit', entity_name={jlit(entity)}, record_id=nav.first_id) if nav.first_id else '#' }}}}">✎ Editar</a>
    <a class="btn btn-sm btn-outline-secondary" title="Lista" href="{{{{ url_for('entity_list', entity_name={jlit(entity)}) }}}}">☰ Lista</a>
    {{% endif %}}
  </div>
</div></div>"""

    if t == "button":
        btype = pick(c.get("btnType"), BTN_TYPES, "submit")
        bclass = pick(c.get("btnClass"), BS_COLORS, "primary")
        return f'<button type="{btype}" class="btn btn-{bclass} mb-3">{esc(c.get("text", "Enviar"))}</button>'

    if t == "heading":
        lvl = to_int(c.get("level"), 1, 6, 2)
        return f'<h{lvl} class="mb-3">{esc(c.get("text", ""))}</h{lvl}>'

    if t == "paragraph":
        return f'<p class="mb-3">{esc(c.get("text", ""))}</p>'

    if t == "divider":
        return '<hr class="my-4">'

    if t == "alert":
        aclass = pick(c.get("alertClass"), BS_COLORS, "info")
        return f'<div class="alert alert-{aclass}" role="alert">{esc(c.get("text", ""))}</div>'

    if t == "card":
        return f'''<div class="card mb-3">
  <div class="card-body">
    <h5 class="card-title">{esc(c.get("title", ""))}</h5>
    <p class="card-text">{esc(c.get("text", ""))}</p>
  </div>
</div>'''

    if t == "table":
        cols = [x.strip() for x in str(c.get("columns") or "").split(",") if x.strip()]
        th = "".join(f'<th scope="col">{esc(x)}</th>' for x in cols)
        td = "".join("<td>—</td>" for _ in cols)
        return f'''<div class="table-responsive mb-3">
  <table class="table table-striped table-hover">
    <thead><tr>{th}</tr></thead>
    <tbody><tr>{td}</tr></tbody>
  </table>
</div>'''

    if t == "image":
        src = safe_image_url(c.get("src", ""))
        if not src:
            return '<!-- imagem sem URL válida -->'
        return (f'<img src="{esc(src)}" class="img-fluid mb-3 rounded" loading="lazy" '
                f'alt="{esc(c.get("alt", ""))}">')

    return f'<!-- componente desconhecido: {esc(t)} -->'

def gen_index_html(title, comps):
    parts = [
        '{% extends "base.html" %}',
        '{% block title %}' + esc(title) + '{% endblock %}',
        '{% block content %}',
        '  <div class="row justify-content-center">',
        '    <div class="col-lg-8">',
        '      <div class="card shadow-sm">',
        '        <div class="card-body">',
        '          <h2 class="card-title mb-4">' + esc(title) + '</h2>',
        '          <form method="POST" enctype="multipart/form-data">',
        '            <input type="hidden" name="_csrf" value="{{ csrf_token() }}">',
        '            <div class="row">',
    ]
    for c in comps:
        half = c.get("width") == "half" and c.get("type") in DATA_TYPES
        block = f'<div class="{"col-md-6" if half else "col-12"}">\n' + _ind(render_jinja_field(c), 2) + '\n</div>'
        parts.extend(_ind(block, 14).split("\n"))
    if not any(c.get("type") == "button" for c in comps):
        parts.append('              <div class="col-12"><button type="submit" class="btn btn-primary">Enviar</button></div>')
    parts += [
        '            </div>',
        '          </form>',
        '        </div>',
        '      </div>',
        '    </div>',
        '  </div>',
        '{% endblock %}',
        '',
    ]
    return "\n".join(parts)


def gen_base_html(title, use_sqlite=True, theme="primary", entities=None):
    nav_extra = ""
    if entities:
        nav_extra += ('\n      <a class="btn btn-sm btn-outline-light" href="{{ url_for(\'entities_index\') }}">Entidades</a>')
    if use_sqlite:
        nav_extra += ('\n      <a class="btn btn-sm btn-outline-light" href="{{ url_for(\'dashboard\') }}">Dashboard</a>')
        nav_extra += ('\n      <a class="btn btn-sm btn-outline-light" href="{{ url_for(\'submissions\') }}">Envios</a>')
    return '''<!doctype html>
<html lang="pt-BR">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{% block title %}__TITLE__{% endblock %}</title>
  <script>
    (function () {
      var t = null;
      try { t = localStorage.getItem("theme"); } catch (e) {}
      document.documentElement.setAttribute("data-bs-theme",
        t || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
    })();
  </script>
  <link href="https://cdn.jsdelivr.net/npm/bootstrap@5.3.2/dist/css/bootstrap.min.css" rel="stylesheet">
</head>
<body class="bg-body-tertiary">
<nav class="navbar bg-__THEME__ mb-4 shadow-sm" data-bs-theme="dark">
  <div class="container">
    <span class="navbar-brand mb-0 h1">__TITLE__</span>
    <div class="d-flex gap-2">
      <a class="btn btn-sm btn-outline-light" href="{{ url_for('index') }}">Formulário</a>__NAV__
      <button id="themeBtn" type="button" class="btn btn-sm btn-outline-light" title="Alternar tema claro/escuro">&#9680;</button>
    </div>
  </div>
</nav>
<main class="container pb-5">
  {% with msgs = get_flashed_messages(with_categories=true) %}
    {% for cat, msg in msgs %}
      <div class="alert alert-{{ cat }} alert-dismissible fade show" role="alert">
        {{ msg }}
        <button type="button" class="btn-close" data-bs-dismiss="alert"></button>
      </div>
    {% endfor %}
  {% endwith %}
  {% block content %}{% endblock %}
</main>
<script src="https://cdn.jsdelivr.net/npm/bootstrap@5.3.2/dist/js/bootstrap.bundle.min.js"></script>
<script>
  (function () {
    function applyPattern(value, pattern) {
      var out = "", i = 0;
      for (var p = 0; p < pattern.length && i < value.length; p++) {
        if (pattern[p] === "#") out += value[i++];
        else out += pattern[p];
      }
      return out;
    }
    function formatMask(kind, raw) {
      var value = String(raw || "");
      if (kind === "cpf") return applyPattern(value.replace(/\\D/g, "").slice(0, 11), "###.###.###-##");
      if (kind === "cep") return applyPattern(value.replace(/\\D/g, "").slice(0, 8), "#####-###");
      if (kind === "cnpj") return applyPattern(value.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 14), "##.###.###/####-##");
      if (kind === "money") {
        var negative = value.trim().charAt(0) === "-";
        var digits = value.replace(/\\D/g, "").replace(/^0+(?=\\d)/, "");
        if (!digits) return "";
        digits = digits.padStart(3, "0");
        var cents = digits.slice(-2);
        var reais = digits.slice(0, -2).replace(/\\B(?=(\\d{3})+(?!\\d))/g, ".");
        return (negative ? "-R$ " : "R$ ") + reais + "," + cents;
      }
      return value;
    }
    document.querySelectorAll("[data-mask]").forEach(function (input) {
      var kind = input.getAttribute("data-mask");
      input.value = formatMask(kind, input.value);
      input.addEventListener("input", function () { input.value = formatMask(kind, input.value); });
      input.addEventListener("blur", function () { input.value = formatMask(kind, input.value); });
    });
  })();
</script>
<script>
  (function () {
    var dirty = false;
    document.querySelectorAll("[data-dirty-form]").forEach(function (form) {
      form.addEventListener("input", function () { dirty = true; });
      form.addEventListener("submit", function () { dirty = false; });
    });
    document.querySelectorAll("[data-confirm-dirty]").forEach(function (link) {
      link.addEventListener("click", function (event) {
        if (dirty && !confirm("Descartar alterações não gravadas?")) event.preventDefault();
      });
    });
    document.addEventListener("keydown", function (event) {
      if (!event.altKey) return;
      var tag = (document.activeElement || {}).tagName || "";
      if (/INPUT|TEXTAREA|SELECT/.test(tag)) return;
      var action = {"Home":"first", "End":"last", "ArrowLeft":"prev", "ArrowRight":"next"}[event.key];
      if (!action) return;
      var link = document.querySelector('[data-nav="' + action + '"]:not(.disabled)');
      if (link) { event.preventDefault(); link.click(); }
    });
  })();
</script>
<script>
  document.getElementById("themeBtn").addEventListener("click", function () {
    var el = document.documentElement;
    var t = el.getAttribute("data-bs-theme") === "dark" ? "light" : "dark";
    el.setAttribute("data-bs-theme", t);
    try { localStorage.setItem("theme", t); } catch (e) {}
  });
</script>
</body>
</html>
'''.replace("__TITLE__", esc(title)).replace("__NAV__", nav_extra).replace(
        "__THEME__", pick(theme, BS_COLORS, "primary"))


def gen_submissions_html():
    return '''{% extends "base.html" %}
{% block title %}Envios{% endblock %}
{% block content %}
<div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
  <h2 class="mb-0">Envios recebidos <span class="badge text-bg-secondary">{{ total }}</span></h2>
  <div class="d-flex flex-wrap gap-2">
    <form class="d-flex gap-2" method="GET" role="search">
      <input name="q" value="{{ q }}" class="form-control form-control-sm" placeholder="Buscar nos envios..." aria-label="Buscar nos envios" style="width:220px">
      <button class="btn btn-sm btn-outline-primary">Buscar</button>
      {% if q %}<a class="btn btn-sm btn-outline-secondary" href="{{ url_for('submissions') }}">Limpar</a>{% endif %}
    </form>
    <a class="btn btn-sm btn-success" href="{{ url_for('export_csv') }}">Exportar CSV</a>
  </div>
</div>
{% if items %}
<div class="table-responsive">
  <table class="table table-striped align-middle">
    <thead><tr><th scope="col">#</th><th scope="col">Data (UTC)</th><th scope="col">Dados</th><th scope="col"><span class="visually-hidden">Ações</span></th></tr></thead>
    <tbody>
    {% for iid, data, ts in items %}
      <tr>
        <td>{{ iid }}</td>
        <td class="text-nowrap">{{ ts }}</td>
        <td>
          {% for k, v in data.items() %}
            <div><strong>{{ k }}:</strong> {{ "—" if v is none else ("Sim" if v is sameas true else ("Não" if v is sameas false else v)) }}</div>
          {% endfor %}
        </td>
        <td class="text-end">
          <form method="POST" action="{{ url_for('delete_submission', sid=iid) }}"
                onsubmit="return confirm('Excluir este envio?')">
            <input type="hidden" name="_csrf" value="{{ csrf_token() }}">
            <button class="btn btn-sm btn-outline-danger">Excluir</button>
          </form>
        </td>
      </tr>
    {% endfor %}
    </tbody>
  </table>
</div>
{% if pages > 1 %}
<nav aria-label="Páginas de envios">
  <ul class="pagination pagination-sm">
    <li class="page-item {{ 'disabled' if page <= 1 else '' }}"><a class="page-link" href="{{ url_for('submissions', page=page-1, q=q) }}">Anterior</a></li>
    <li class="page-item disabled"><span class="page-link">Página {{ page }} de {{ pages }}</span></li>
    <li class="page-item {{ 'disabled' if page >= pages else '' }}"><a class="page-link" href="{{ url_for('submissions', page=page+1, q=q) }}">Próxima</a></li>
  </ul>
</nav>
{% endif %}
{% else %}
<p class="text-muted">{{ "Nenhum envio encontrado para esta busca." if q else "Nenhum envio ainda." }}</p>
{% endif %}
{% endblock %}
'''

def gen_dashboard_html():
    return '''{% extends "base.html" %}
{% block title %}Dashboard{% endblock %}
{% block content %}
<style>
  .dash-bar { height: .65rem; background: var(--bs-tertiary-bg); border-radius: 999px; overflow: hidden; }
  .dash-bar > div { height: 100%; background: var(--bs-primary); border-radius: 999px; }
  .dash-series { display:flex; align-items:flex-end; gap:.35rem; height:180px; border-bottom:1px solid var(--bs-border-color); padding-top:1rem; }
  .dash-col { flex:1 1 0; min-width:0; display:flex; flex-direction:column; align-items:center; justify-content:flex-end; height:100%; }
  .dash-col .bar { width:min(34px,80%); background:var(--bs-primary); border-radius:.35rem .35rem 0 0; min-height:2px; }
  .dash-col .value { font-size:.72rem; font-weight:600; }
  .dash-labels { display:flex; gap:.35rem; }
  .dash-labels span { flex:1 1 0; min-width:0; text-align:center; font-size:.68rem; color:var(--bs-secondary-color); overflow:hidden; }
</style>
<div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
  <h2 class="mb-0">Dashboard</h2>
  <form method="GET" class="d-flex align-items-center gap-2">
    <label class="small" for="days">Período</label>
    <select id="days" name="days" class="form-select form-select-sm" onchange="this.form.submit()">
      {% for option in [7, 14, 30, 90] %}
      <option value="{{ option }}" {{ 'selected' if days == option else '' }}>{{ option }} dias</option>
      {% endfor %}
    </select>
    <a class="btn btn-sm btn-outline-secondary" href="{{ url_for('dashboard_json', days=days) }}">JSON</a>
  </form>
</div>

<div class="row g-3 mb-3">
  {% for label, value in [
    ('Registros', kpis.records), ('Envios', kpis.submissions),
    ('Criados hoje', kpis.today), ('No período', kpis.period),
    ('Entidades', kpis.entities)] %}
  <div class="col-6 col-md">
    <div class="card shadow-sm h-100"><div class="card-body">
      <div class="small text-body-secondary">{{ label }}</div>
      <div class="fs-3 fw-semibold">{{ value }}</div>
    </div></div>
  </div>
  {% endfor %}
</div>

{% if not kpis.records and not kpis.submissions %}
<div class="alert alert-info">Ainda não há dados. Cadastre registros nas entidades ou receba envios para os gráficos aparecerem.</div>
{% endif %}

<div class="row g-3">
  <div class="col-lg-7">
    <div class="card shadow-sm h-100"><div class="card-body">
      <h5>Registros criados por dia</h5>
      <div class="dash-series" role="img" aria-label="Gráfico de registros criados por dia">
        {% for point in series %}
        <div class="dash-col" title="{{ point.date }}: {{ point.count }}">
          <span class="value">{{ point.count if point.count else '' }}</span>
          <div class="bar" style="height: {{ point.percent }}%"></div>
        </div>
        {% endfor %}
      </div>
      <div class="dash-labels mt-1">
        {% for point in series %}<span>{{ point.label }}</span>{% endfor %}
      </div>
    </div></div>
  </div>
  <div class="col-lg-5">
    <div class="card shadow-sm h-100"><div class="card-body">
      <h5>Registros por entidade</h5>
      {% for card in entity_cards %}
      <div class="mb-3">
        <div class="d-flex justify-content-between small">
          <a href="{{ url_for('entity_list', entity_name=card.entity.name) }}">{{ card.entity.label }}</a>
          <strong>{{ card.count }}</strong>
        </div>
        <div class="dash-bar"><div style="width: {{ card.percent }}%"></div></div>
        {% if card.last_label %}<div class="small text-body-secondary">Último: {{ card.last_label }} · {{ card.last_date }}</div>{% endif %}
      </div>
      {% else %}
      <p class="text-body-secondary small mb-0">Nenhuma entidade configurada.</p>
      {% endfor %}
    </div></div>
  </div>
</div>

{% if numeric %}
<div class="row g-3 mt-1">
  {% for item in numeric %}
  <div class="col-md-6 col-xl-3">
    <div class="card shadow-sm h-100"><div class="card-body">
      <div class="small text-body-secondary">{{ item.entity_label }} · {{ item.field_label }}</div>
      <div class="fs-5 fw-semibold">{{ item.total }}</div>
      <div class="small text-body-secondary">Média {{ item.average }} · Mín. {{ item.minimum }} · Máx. {{ item.maximum }}</div>
    </div></div>
  </div>
  {% endfor %}
</div>
{% endif %}

{% if distributions %}
<div class="row g-3 mt-1">
  {% for chart in distributions %}
  <div class="col-lg-6">
    <div class="card shadow-sm h-100"><div class="card-body">
      <h5>{{ chart.title }}</h5>
      {% for item in chart["items"] %}
      <div class="mb-2">
        <div class="d-flex justify-content-between small"><span>{{ item.label }}</span><strong>{{ item.count }} · {{ item.percent }}%</strong></div>
        <div class="dash-bar"><div style="width: {{ item.percent }}%"></div></div>
      </div>
      {% endfor %}
    </div></div>
  </div>
  {% endfor %}
</div>
{% endif %}

<div class="card shadow-sm mt-3"><div class="card-body">
  <h5>Últimos registros</h5>
  {% if recent %}
  <div class="table-responsive"><table class="table table-sm align-middle mb-0">
    <thead><tr><th>Entidade</th><th>Registro</th><th>Criado em (UTC)</th><th></th></tr></thead>
    <tbody>
      {% for item in recent %}
      <tr>
        <td>{{ item.entity_label }}</td><td>{{ item.label }}</td><td>{{ item.created_at }}</td>
        <td class="text-end"><a class="btn btn-sm btn-outline-primary" href="{{ url_for('entity_detail', entity_name=item.entity_name, record_id=item.record_id) }}">Abrir</a></td>
      </tr>
      {% endfor %}
    </tbody>
  </table></div>
  {% else %}
  <p class="text-body-secondary small mb-0">Nenhum registro ainda.</p>
  {% endif %}
</div></div>
{% endblock %}
'''


def gen_entities_html():
    return '''{% extends "base.html" %}
{% block title %}Entidades{% endblock %}
{% block content %}
<h2 class="mb-3">Entidades</h2>
<div class="row g-3">
  {% for entity in entities %}
  <div class="col-md-6 col-lg-4">
    <div class="card h-100 shadow-sm"><div class="card-body">
      <div class="d-flex justify-content-between align-items-start gap-2">
        <h5 class="card-title">{{ entity.label }}</h5>
        <span class="badge text-bg-secondary">{{ entity.count }}</span>
      </div>
      <p class="text-body-secondary small">{{ entity.fields|length }} campo(s)</p>
      <a class="btn btn-primary btn-sm" href="{{ url_for('entity_list', entity_name=entity.name) }}">Abrir CRUD</a>
      <a class="btn btn-outline-secondary btn-sm" href="{{ url_for('entity_new', entity_name=entity.name) }}">Novo registro</a>
    </div></div>
  </div>
  {% endfor %}
</div>
{% endblock %}
'''


def gen_entity_list_html():
    return '''{% extends "base.html" %}
{% block title %}{{ entity.label }}{% endblock %}
{% block content %}
<div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
  <h2 class="mb-0">{{ entity.label }} <span class="badge text-bg-secondary">{{ total }}</span></h2>
  <div class="d-flex flex-wrap gap-2">
    <form class="d-flex gap-2" method="GET" role="search">
      <input name="q" value="{{ q }}" class="form-control form-control-sm" placeholder="Buscar..." aria-label="Buscar registros" style="width:220px">
      <input type="hidden" name="sort" value="{{ sort }}"><input type="hidden" name="dir" value="{{ direction }}">
      {% if filter_field %}<input type="hidden" name="filter_field" value="{{ filter_field }}"><input type="hidden" name="filter_value" value="{{ filter_value }}">{% endif %}
      <button class="btn btn-sm btn-outline-primary">Buscar</button>
      {% if q %}<a class="btn btn-sm btn-outline-secondary" href="{{ url_for('entity_list', entity_name=entity.name) }}">Limpar</a>{% endif %}
    </form>
    <a class="btn btn-sm btn-success" href="{{ url_for('entity_export_csv', entity_name=entity.name) }}">CSV</a>
    <a class="btn btn-sm btn-primary" href="{{ url_for('entity_new', entity_name=entity.name) }}">＋ Novo</a>
  </div>
</div>
{% if filter_field %}
<div class="alert alert-info py-2">Filtro: <strong>{{ filter_label }}</strong> = #{{ filter_value }}
  <a class="alert-link" href="{{ url_for('entity_list', entity_name=entity.name) }}">limpar</a></div>
{% endif %}
{% if entity.showNavigator %}
<div class="card mb-3"><div class="card-body py-2"><div class="d-flex flex-wrap align-items-center gap-1" role="toolbar" aria-label="Navegador de páginas">
  <a class="btn btn-sm btn-outline-secondary {{ 'disabled' if page <= 1 else '' }}" data-nav="first" title="Primeira página" href="{{ url_for('entity_list', entity_name=entity.name, q=q, sort=sort, dir=direction, page=1, filter_field=filter_field, filter_value=filter_value) }}">|◀</a>
  <a class="btn btn-sm btn-outline-secondary {{ 'disabled' if page <= 1 else '' }}" data-nav="prev" title="Página anterior" href="{{ url_for('entity_list', entity_name=entity.name, q=q, sort=sort, dir=direction, page=page-1, filter_field=filter_field, filter_value=filter_value) }}">◀</a>
  <span class="badge text-bg-secondary px-3 py-2">{{ page }} / {{ pages }} · {{ total }} registro(s)</span>
  <a class="btn btn-sm btn-outline-secondary {{ 'disabled' if page >= pages else '' }}" data-nav="next" title="Próxima página" href="{{ url_for('entity_list', entity_name=entity.name, q=q, sort=sort, dir=direction, page=page+1, filter_field=filter_field, filter_value=filter_value) }}">▶</a>
  <a class="btn btn-sm btn-outline-secondary {{ 'disabled' if page >= pages else '' }}" data-nav="last" title="Última página" href="{{ url_for('entity_list', entity_name=entity.name, q=q, sort=sort, dir=direction, page=pages, filter_field=filter_field, filter_value=filter_value) }}">▶|</a>
  <span class="vr mx-1"></span>
  <a class="btn btn-sm btn-outline-success" href="{{ url_for('entity_new', entity_name=entity.name, **({filter_field: filter_value} if filter_field else {})) }}">＋ Novo</a>
  <a class="btn btn-sm btn-outline-secondary" href="{{ url_for('entity_list', entity_name=entity.name, q=q, sort=sort, dir=direction, page=page, filter_field=filter_field, filter_value=filter_value) }}">↻ Atualizar</a>
</div></div></div>
{% endif %}
{% if rows %}
<div class="table-responsive">
<table class="table table-striped align-middle">
  <thead><tr>
    <th scope="col"><a href="{{ url_for('entity_list', entity_name=entity.name, q=q, sort='id', dir='asc' if sort=='id' and direction=='desc' else 'desc', filter_field=filter_field, filter_value=filter_value) }}">#</a></th>
    {% for field in columns %}
    <th scope="col"><a href="{{ url_for('entity_list', entity_name=entity.name, q=q, sort=field.name, dir='asc' if sort==field.name and direction=='desc' else 'desc', filter_field=filter_field, filter_value=filter_value) }}">{{ field.label }}{% if sort==field.name %} {{ '↑' if direction=='asc' else '↓' }}{% endif %}</a></th>
    {% endfor %}
    <th scope="col"><span class="visually-hidden">Ações</span></th>
  </tr></thead>
  <tbody>
  {% for row in rows %}
    <tr>
      <td>{{ row.id }}</td>
      {% for field in columns %}
      <td>{{ row.display[field.name] }}</td>
      {% endfor %}
      <td class="text-end text-nowrap">
        <a class="btn btn-sm btn-outline-secondary" href="{{ url_for('entity_detail', entity_name=entity.name, record_id=row.id) }}">Ver</a>
        <a class="btn btn-sm btn-outline-primary" href="{{ url_for('entity_edit', entity_name=entity.name, record_id=row.id) }}">Editar</a>
        <form class="d-inline" method="POST" action="{{ url_for('entity_delete', entity_name=entity.name, record_id=row.id) }}" onsubmit="return confirm('Excluir este registro?')">
          <input type="hidden" name="_csrf" value="{{ csrf_token() }}">
          <button class="btn btn-sm btn-outline-danger">Excluir</button>
        </form>
      </td>
    </tr>
  {% endfor %}
  </tbody>
</table>
</div>
{% if pages > 1 %}
<nav aria-label="Páginas"><ul class="pagination pagination-sm">
  <li class="page-item {{ 'disabled' if page <= 1 else '' }}"><a class="page-link" href="{{ url_for('entity_list', entity_name=entity.name, q=q, sort=sort, dir=direction, page=page-1, filter_field=filter_field, filter_value=filter_value) }}">Anterior</a></li>
  <li class="page-item disabled"><span class="page-link">Página {{ page }} de {{ pages }}</span></li>
  <li class="page-item {{ 'disabled' if page >= pages else '' }}"><a class="page-link" href="{{ url_for('entity_list', entity_name=entity.name, q=q, sort=sort, dir=direction, page=page+1, filter_field=filter_field, filter_value=filter_value) }}">Próxima</a></li>
</ul></nav>
{% endif %}
{% else %}
<p class="text-muted">{{ "Nenhum registro encontrado para esta busca." if q else "Nenhum registro ainda." }}</p>
{% endif %}
{% endblock %}
'''


def gen_entity_detail_html():
    return '''{% extends "base.html" %}
{% block title %}{{ entity.label }} #{{ row.id }}{% endblock %}
{% block content %}
<div class="d-flex flex-wrap justify-content-between align-items-center gap-2 mb-3">
  <h2 class="mb-0">{{ entity.label }} <span class="text-body-secondary">#{{ row.id }}</span></h2>
  <a class="btn btn-sm btn-outline-secondary" href="{{ url_for('entity_list', entity_name=entity.name) }}">☰ Lista</a>
</div>
{% if entity.showNavigator %}
<div class="card mb-3"><div class="card-body py-2">
  <div class="d-flex flex-wrap align-items-center gap-1" role="toolbar" aria-label="Navegador {{ entity.label }}">
    <a class="btn btn-sm btn-outline-secondary {{ 'disabled' if not nav.prev_id else '' }}" data-nav="first" title="Primeiro (Alt+Home)" aria-label="Primeiro" href="{{ url_for('entity_detail', entity_name=entity.name, record_id=nav.first_id) if nav.first_id else '#' }}">|◀</a>
    <a class="btn btn-sm btn-outline-secondary {{ 'disabled' if not nav.prev_id else '' }}" data-nav="prev" title="Anterior (Alt+←)" aria-label="Anterior" href="{{ url_for('entity_detail', entity_name=entity.name, record_id=nav.prev_id) if nav.prev_id else '#' }}">◀</a>
    <span class="badge text-bg-secondary px-3 py-2">{{ nav.position }} / {{ nav.total }}</span>
    <a class="btn btn-sm btn-outline-secondary {{ 'disabled' if not nav.next_id else '' }}" data-nav="next" title="Próximo (Alt+→)" aria-label="Próximo" href="{{ url_for('entity_detail', entity_name=entity.name, record_id=nav.next_id) if nav.next_id else '#' }}">▶</a>
    <a class="btn btn-sm btn-outline-secondary {{ 'disabled' if not nav.next_id else '' }}" data-nav="last" title="Último (Alt+End)" aria-label="Último" href="{{ url_for('entity_detail', entity_name=entity.name, record_id=nav.last_id) if nav.last_id else '#' }}">▶|</a>
    <span class="vr mx-1"></span>
    <a class="btn btn-sm btn-outline-success" title="Novo registro" href="{{ url_for('entity_new', entity_name=entity.name) }}">＋ Novo</a>
    <a class="btn btn-sm btn-outline-primary" title="Editar registro" href="{{ url_for('entity_edit', entity_name=entity.name, record_id=row.id) }}">✎ Editar</a>
    <form class="d-inline" method="POST" action="{{ url_for('entity_delete', entity_name=entity.name, record_id=row.id) }}" onsubmit="return confirm('Excluir este registro?')">
      <input type="hidden" name="_csrf" value="{{ csrf_token() }}">
      <button class="btn btn-sm btn-outline-danger" title="Excluir registro">🗑 Excluir</button>
    </form>
    <a class="btn btn-sm btn-outline-secondary" title="Atualizar" href="{{ url_for('entity_detail', entity_name=entity.name, record_id=row.id) }}">↻ Atualizar</a>
  </div>
</div></div>
{% endif %}
<div class="card shadow-sm"><div class="card-body">
  <dl class="row mb-0">
    {% for field in entity.fields %}
    <dt class="col-sm-3">{{ field.label }}</dt>
    <dd class="col-sm-9">{{ row.display[field.name] }}</dd>
    {% endfor %}
    <dt class="col-sm-3">Criado em (UTC)</dt><dd class="col-sm-9">{{ row.created_at }}</dd>
    <dt class="col-sm-3">Atualizado em (UTC)</dt><dd class="col-sm-9">{{ row.updated_at }}</dd>
  </dl>
</div></div>
{% for child in children %}
<div class="card mt-3"><div class="card-body py-2">
  <div class="d-flex flex-wrap align-items-center gap-1" role="toolbar" aria-label="Navegador {{ child.entity.label }}">
    <strong class="small me-2">{{ child.entity.label }} relacionados</strong>
    <span class="badge text-bg-secondary px-3 py-2">{{ child.count }}</span>
    <a class="btn btn-sm btn-outline-secondary {{ 'disabled' if not child.first_id else '' }}" title="Primeiro relacionado" href="{{ url_for('entity_detail', entity_name=child.entity.name, record_id=child.first_id) if child.first_id else '#' }}">|◀</a>
    <a class="btn btn-sm btn-outline-secondary {{ 'disabled' if not child.last_id else '' }}" title="Último relacionado" href="{{ url_for('entity_detail', entity_name=child.entity.name, record_id=child.last_id) if child.last_id else '#' }}">▶|</a>
    <span class="vr mx-1"></span>
    <a class="btn btn-sm btn-outline-success" href="{{ url_for('entity_new', entity_name=child.entity.name, **{child.field.name: row.id}) }}">＋ Novo</a>
    <a class="btn btn-sm btn-outline-secondary" href="{{ url_for('entity_list', entity_name=child.entity.name, filter_field=child.field.name, filter_value=row.id) }}">☰ Lista filtrada</a>
  </div>
</div></div>
{% endfor %}
{% endblock %}
'''

def gen_entity_form_html():
    return '''{% extends "base.html" %}
{% block title %}{{ "Editar" if record_id else "Novo" }} · {{ entity.label }}{% endblock %}
{% block content %}
<div class="row justify-content-center"><div class="col-lg-8">
<div class="card shadow-sm"><div class="card-body">
  <h2 class="card-title mb-3">{{ "Editar" if record_id else "Novo registro" }} · {{ entity.label }}</h2>
  {% if entity.showNavigator %}
  <div class="d-flex flex-wrap align-items-center gap-1 mb-3" role="toolbar" aria-label="Navegador {{ entity.label }}">
    <a class="btn btn-sm btn-outline-secondary {{ 'disabled' if not nav.prev_id else '' }}" data-nav="first" data-confirm-dirty title="Primeiro" href="{{ url_for('entity_detail', entity_name=entity.name, record_id=nav.first_id) if nav.first_id else '#' }}">|◀</a>
    <a class="btn btn-sm btn-outline-secondary {{ 'disabled' if not nav.prev_id else '' }}" data-nav="prev" data-confirm-dirty title="Anterior" href="{{ url_for('entity_detail', entity_name=entity.name, record_id=nav.prev_id) if nav.prev_id else '#' }}">◀</a>
    <span class="badge text-bg-secondary px-3 py-2">{{ nav.position }} / {{ nav.total }}</span>
    <a class="btn btn-sm btn-outline-secondary {{ 'disabled' if not nav.next_id else '' }}" data-nav="next" data-confirm-dirty title="Próximo" href="{{ url_for('entity_detail', entity_name=entity.name, record_id=nav.next_id) if nav.next_id else '#' }}">▶</a>
    <a class="btn btn-sm btn-outline-secondary {{ 'disabled' if not nav.next_id else '' }}" data-nav="last" data-confirm-dirty title="Último" href="{{ url_for('entity_detail', entity_name=entity.name, record_id=nav.last_id) if nav.last_id else '#' }}">▶|</a>
    <span class="vr mx-1"></span>
    <a class="btn btn-sm btn-outline-success" data-confirm-dirty href="{{ url_for('entity_new', entity_name=entity.name) }}">＋ Novo</a>
    <a class="btn btn-sm btn-outline-secondary" data-confirm-dirty href="{{ url_for('entity_list', entity_name=entity.name) }}">☰ Lista</a>
    <span class="small text-body-secondary ms-2">{{ "Editando" if record_id else "Inserindo" }} — Gravar confirma, Cancelar descarta.</span>
  </div>
  {% endif %}
  <form method="POST" enctype="multipart/form-data" data-dirty-form>
    <input type="hidden" name="_csrf" value="{{ csrf_token() }}">
    <div class="row">
    {% for field in entity.fields %}
      {% set value = values.get(field.name, "") %}
      {% set error = errors.get(field.name) %}
      <div class="{{ 'col-md-6' if field.width == 'half' else 'col-12' }}">
      {% if field.type == 'checkbox' %}
        <div class="mb-3"><div class="form-check">
          <input class="form-check-input {{ 'is-invalid' if error else '' }}" type="checkbox" name="{{ field.name }}" id="fld_{{ field.name }}" value="on" {{ 'checked' if value in [1, true, 'on'] else '' }}>
          <label class="form-check-label" for="fld_{{ field.name }}">{{ field.label }}{% if field.required %} <span class="text-danger">*</span>{% endif %}</label>
        </div>
        {% if error %}<div class="invalid-feedback d-block">{{ error }}</div>{% endif %}
        {% if field.help %}<div class="form-text">{{ field.help }}</div>{% endif %}</div>
      {% elif field.type == 'radio' %}
        <fieldset class="mb-3"><legend class="form-label">{{ field.label }}{% if field.required %} <span class="text-danger">*</span>{% endif %}</legend>
          {% for option in field.choices %}
          <div class="form-check">
            <input class="form-check-input {{ 'is-invalid' if error else '' }}" type="radio" name="{{ field.name }}" id="rad_{{ field.name }}_{{ loop.index0 }}" value="{{ option }}" {{ 'checked' if value == option else '' }} {{ 'required' if field.required else '' }}>
            <label class="form-check-label" for="rad_{{ field.name }}_{{ loop.index0 }}">{{ option }}</label>
          </div>
          {% endfor %}
          {% if error %}<div class="invalid-feedback d-block">{{ error }}</div>{% endif %}
          {% if field.help %}<div class="form-text">{{ field.help }}</div>{% endif %}
        </fieldset>
      {% else %}
        <div class="mb-3">
          <label class="form-label" for="fld_{{ field.name }}">{{ field.label }}{% if field.required %} <span class="text-danger">*</span>{% endif %}</label>
          {% if field.type == 'textarea' %}
            <textarea class="form-control {{ 'is-invalid' if error else '' }}" id="fld_{{ field.name }}" name="{{ field.name }}" rows="{{ field.rows or 3 }}" placeholder="{{ field.placeholder or '' }}" {% if field.minLength %}minlength="{{ field.minLength }}"{% endif %} {% if field.maxLength %}maxlength="{{ field.maxLength }}"{% endif %} {{ 'required' if field.required else '' }}>{{ value if value is not none else '' }}</textarea>
          {% elif field.type == 'select' %}
            <select class="form-select {{ 'is-invalid' if error else '' }}" id="fld_{{ field.name }}" name="{{ field.name }}" {{ 'required' if field.required else '' }}>
              <option value="">— escolha —</option>
              {% for option in field.choices %}<option value="{{ option }}" {{ 'selected' if value == option else '' }}>{{ option }}</option>{% endfor %}
            </select>
          {% elif field.type == 'm2m' %}
            {% set selected = values.getlist(field.name) if values.getlist is defined else values.get(field.name, []) %}
            {% set selected_ids = selected | map('string') | list %}
            <div class="border rounded p-2 {{ 'border-danger' if error else '' }}" style="max-height: 220px; overflow:auto">
              {% for option_id, option_label in relation_options.get(field.name, []) %}
              <div class="form-check">
                <input class="form-check-input" type="checkbox" id="fld_{{ field.name }}_{{ option_id }}"
                  name="{{ field.name }}" value="{{ option_id }}"
                  {{ 'checked' if option_id|string in selected_ids else '' }}>
                <label class="form-check-label" for="fld_{{ field.name }}_{{ option_id }}">{{ option_label }}</label>
              </div>
              {% else %}
              <span class="text-body-secondary small">Nenhum registro relacionado cadastrado ainda.</span>
              {% endfor %}
            </div>
            <div class="form-text">Selecione um ou mais. A tabela de junção é criada automaticamente.</div>
          {% elif field.type == 'relation' %}
            <select class="form-select {{ 'is-invalid' if error else '' }}" id="fld_{{ field.name }}" name="{{ field.name }}" {{ 'required' if field.required else '' }}>
              <option value="">— escolha —</option>
              {% for option_id, option_label in relation_options.get(field.name, []) %}
              <option value="{{ option_id }}" {{ 'selected' if value|string == option_id|string else '' }}>{{ option_label }}</option>
              {% endfor %}
            </select>
            {% if not relation_options.get(field.name) %}<div class="form-text">Cadastre primeiro um registro relacionado.</div>{% endif %}
          {% elif field.type in ['cpf', 'cnpj', 'cep', 'money'] %}
            <input type="text" class="form-control {{ 'is-invalid' if error else '' }}" id="fld_{{ field.name }}" name="{{ field.name }}"
              value="{{ value if value is not none else '' }}" data-mask="{{ field.type }}"
              inputmode="{{ 'text' if field.type == 'cnpj' else 'numeric' }}"
              maxlength="{{ {'cpf':14,'cnpj':18,'cep':9,'money':24}[field.type] }}"
              placeholder="{{ field.placeholder or {'cpf':'000.000.000-00','cnpj':'00.000.000/0000-00','cep':'00000-000','money':'R$ 0,00'}[field.type] }}"
              {% if field.autocomplete %}autocomplete="{{ field.autocomplete }}"{% endif %}
              {{ 'required' if field.required else '' }}>
          {% elif field.type == 'file' %}
            <input type="file" class="form-control {{ 'is-invalid' if error else '' }}" id="fld_{{ field.name }}" name="{{ field.name }}" accept=".png,.jpg,.jpeg,.gif,.pdf,.txt,.csv,.doc,.docx,.xls,.xlsx" {{ 'required' if field.required and not value else '' }}>
            {% if value %}<div class="form-text">Arquivo atual: {{ value }}. Envie outro para substituir.</div>{% endif %}
          {% else %}
            <input type="{{ field.type }}" class="form-control {{ 'is-invalid' if error else '' }}" id="fld_{{ field.name }}" name="{{ field.name }}"
              value="{{ '' if field.type == 'password' or value is none else value }}" placeholder="{{ field.placeholder or '' }}"
              {% if field.autocomplete %}autocomplete="{{ field.autocomplete }}"{% endif %}
              {% if field.minLength %}minlength="{{ field.minLength }}"{% endif %}
              {% if field.maxLength %}maxlength="{{ field.maxLength }}"{% endif %}
              {% if field.min %}min="{{ field.min }}"{% endif %}
              {% if field.max %}max="{{ field.max }}"{% endif %}
              {% if field.type == 'number' %}step="{{ field.step or 'any' }}"{% endif %}
              {{ 'required' if field.required and not (field.type == 'password' and record_id) else '' }}>
            {% if field.type == 'password' and record_id %}<div class="form-text">Deixe em branco para manter a senha atual.</div>{% endif %}
          {% endif %}
          {% if error %}<div class="invalid-feedback d-block">{{ error }}</div>{% endif %}
          {% if field.help %}<div class="form-text">{{ field.help }}</div>{% endif %}
        </div>
      {% endif %}
      </div>
    {% endfor %}
    </div>
    <div class="d-flex gap-2">
      <button class="btn btn-primary" type="submit" title="Gravar (Post)">✓ Gravar</button>
      <a class="btn btn-outline-secondary" data-confirm-dirty href="{{ url_for('entity_detail', entity_name=entity.name, record_id=record_id) if record_id else url_for('entity_list', entity_name=entity.name) }}">✕ Cancelar</a>
    </div>
  </form>
</div></div>
</div></div>
{% endblock %}
'''


_APP_HEAD = '''"""
__DOC__ — aplicativo Flask gerado automaticamente.

Instalação:  pip install -r requirements.txt
Execução:    python app.py
"""
import csv
import io
import json
import math
import os
import re
import secrets
import sqlite3
import uuid
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from urllib.parse import urlparse

from flask import (Flask, Response, abort, flash, jsonify, redirect,
                   render_template, request, session, url_for)
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.security import generate_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
APP_ENV = os.environ.get("APP_ENV", "development").strip().lower()
if APP_ENV == "production" and not os.environ.get("SECRET_KEY"):
    raise RuntimeError(
        "SECRET_KEY é obrigatória em produção (APP_ENV=production). "
        "Defina-a nas variáveis de ambiente da plataforma.")
app.secret_key = os.environ.get("SECRET_KEY") or secrets.token_hex(32)
if os.environ.get("TRUST_PROXY") == "1":
    # Só atrás de proxy confiável (Render/Docker reverse proxy).
    app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)
if APP_ENV == "production" and not os.environ.get("ADMIN_PASSWORD"):
    app.logger.warning(
        "ADMIN_PASSWORD não definida: área administrativa ficará bloqueada (503).")
if APP_ENV == "production" and os.environ.get("COOKIE_SECURE") != "1":
    app.logger.warning(
        "COOKIE_SECURE != 1 em produção: ative atrás de HTTPS.")
app.config.update(
    MAX_CONTENT_LENGTH=8 * 1024 * 1024,  # 8 MB por requisição
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("COOKIE_SECURE") == "1",
)

BASE = os.path.dirname(os.path.abspath(__file__))
# DATA_DIR aponta para disco persistente/volume em produção.
# Sem ele, banco e uploads ficam ao lado do app.py (efêmero no Render free).
DATA_DIR = os.path.abspath(os.environ.get("DATA_DIR") or BASE)
UPLOAD_DIR = os.path.join(DATA_DIR, "uploads")
DB_PATH = os.path.join(DATA_DIR, "app.db")
os.makedirs(DATA_DIR, exist_ok=True)
ALLOWED_EXT = {"png", "jpg", "jpeg", "gif", "pdf", "txt", "csv",
               "doc", "docx", "xls", "xlsx"}

# Definição do formulário (gerada pelo construtor)
FIELDS = __FIELDS__

# Entidades relacionais (geradas pelo construtor)
ENTITIES = __ENTITIES__


def csrf_token():
    token = session.get("_csrf")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf"] = token
    return token


app.jinja_env.globals["csrf_token"] = csrf_token


@app.route("/health")
def health():
    database = "disabled"
    try:
        if "get_db" not in globals():
            return jsonify(ok=True, database=database, env=APP_ENV)
        con = get_db()
        try:
            con.execute("SELECT 1").fetchone()
            database = "ok"
        finally:
            con.close()
    except Exception:
        database = "error"
    ok = database != "error"
    return jsonify(ok=ok, database=database, env=APP_ENV), 200 if ok else 503


def _navigator_state(entity_name, record_id=None):
    """Estado estilo DBNavigator: posição/total e IDs de movimentação."""
    if entity_name not in ENTITIES:
        return {"position": 0, "total": 0, "first_id": None,
                "prev_id": None, "next_id": None, "last_id": None}
    table = '"' + entity_name.replace('"', '""') + '"'
    con = get_db()
    try:
        total = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
        first = con.execute(f"SELECT MIN(id) FROM {table}").fetchone()[0]
        last = con.execute(f"SELECT MAX(id) FROM {table}").fetchone()[0]
        position = prev_id = next_id = None
        if record_id is not None:
            position = con.execute(
                f"SELECT COUNT(*) FROM {table} WHERE id <= ?", (record_id,)).fetchone()[0]
            row = con.execute(
                f"SELECT MAX(id) FROM {table} WHERE id < ?", (record_id,)).fetchone()
            prev_id = row[0] if row else None
            row = con.execute(
                f"SELECT MIN(id) FROM {table} WHERE id > ?", (record_id,)).fetchone()
            next_id = row[0] if row else None
        else:
            position = 1 if total else 0
            next_id = con.execute(
                f"SELECT MIN(id) FROM {table} WHERE id > ?", (first,)).fetchone()[0] if first else None
    finally:
        con.close()
    return {"position": position or 0, "total": total, "first_id": first,
            "prev_id": prev_id, "next_id": next_id, "last_id": last}


def _navigators():
    return {name: _navigator_state(name) for name in ENTITIES}


def _dashboard_counts():
    try:
        con = get_db()
    except Exception:
        return {"records": 0, "submissions": 0, "today": 0}
    try:
        submissions = con.execute("SELECT COUNT(*) FROM submissions").fetchone()[0]
        today = con.execute(
            "SELECT COUNT(*) FROM submissions "
            "WHERE date(created_at, '-3 hours') = date('now', '-3 hours')").fetchone()[0]
        records = 0
        for entity_name in ENTITIES:
            table = '"' + entity_name.replace('"', '""') + '"'
            records += con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            today += con.execute(
                f"SELECT COUNT(*) FROM {table} "
                "WHERE date(created_at, '-3 hours') = date('now', '-3 hours')").fetchone()[0]
        return {"records": records, "submissions": submissions, "today": today}
    except Exception:
        return {"records": 0, "submissions": 0, "today": 0}
    finally:
        con.close()


def validate_csrf():
    expected = session.get("_csrf", "")
    supplied = request.form.get("_csrf", "")
    if not expected or not secrets.compare_digest(expected, supplied):
        abort(400, "Sessão expirada. Recarregue a página e tente novamente.")


@app.after_request
def security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; img-src 'self' https: data:; "
        "style-src 'self' https://cdn.jsdelivr.net; "
        "script-src 'self' https://cdn.jsdelivr.net 'unsafe-inline'; "
        "font-src 'self' https://cdn.jsdelivr.net; base-uri 'self'; form-action 'self'")
    return response


def valid_file_signature(upload, ext):
    """Confere a assinatura dos formatos binários mais comuns."""
    head = upload.stream.read(16)
    upload.stream.seek(0)
    signatures = {
        "png": [b"\\x89PNG\\r\\n\\x1a\\n"],
        "jpg": [b"\\xff\\xd8\\xff"],
        "jpeg": [b"\\xff\\xd8\\xff"],
        "gif": [b"GIF87a", b"GIF89a"],
        "pdf": [b"%PDF-"],
        "docx": [b"PK\\x03\\x04"],
        "xlsx": [b"PK\\x03\\x04"],
        "doc": [b"\\xd0\\xcf\\x11\\xe0"],
        "xls": [b"\\xd0\\xcf\\x11\\xe0"],
    }
    expected = signatures.get(ext)
    return expected is None or any(head.startswith(sig) for sig in expected)

def _only_digits(value):
    return re.sub(r"\\D", "", str(value or ""))


def _valid_cpf(value):
    digits = _only_digits(value)
    if len(digits) != 11 or len(set(digits)) == 1:
        return False
    for size in (9, 10):
        total = sum(int(digits[i]) * (size + 1 - i) for i in range(size))
        check = (total * 10) % 11
        if check == 10:
            check = 0
        if check != int(digits[size]):
            return False
    return True


def _clean_cnpj(value):
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())


def _valid_cnpj(value):
    # Aceita CNPJ numérico e o novo formato alfanumérico (12 caracteres + 2 DVs).
    cnpj = _clean_cnpj(value)
    if len(cnpj) != 14 or len(set(cnpj)) == 1 or not cnpj[-2:].isdigit():
        return False
    values = [ord(ch) - 48 for ch in cnpj]
    for size, weights in (
        (12, [5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]),
        (13, [6, 5, 4, 3, 2, 9, 8, 7, 6, 5, 4, 3, 2]),
    ):
        remainder = sum(values[i] * weights[i] for i in range(size)) % 11
        check = 0 if remainder < 2 else 11 - remainder
        if check != values[size]:
            return False
    return True


def _parse_money_cents(value):
    """Converte moeda pt-BR para centavos inteiros; None se inválido."""
    text = str(value or "").strip().replace("R$", "").replace("\\xa0", "").strip()
    if not text:
        return None
    negative = text.startswith("-")
    if negative:
        text = text[1:].strip()
    if "," in text:
        if text.count(",") != 1:
            return None
        integer, decimal = text.split(",")
        if not re.fullmatch(r"\\d{1,3}(\\.\\d{3})*|\\d+", integer):
            return None
        if not re.fullmatch(r"\\d{1,2}", decimal):
            return None
        cents = int(integer.replace(".", "")) * 100 + int(decimal.ljust(2, "0"))
    elif "." in text:
        if re.fullmatch(r"\\d{1,3}(\\.\\d{3})+", text):
            cents = int(text.replace(".", "")) * 100
        elif re.fullmatch(r"\\d+\\.\\d{1,2}", text):
            integer, decimal = text.split(".")
            cents = int(integer) * 100 + int(decimal.ljust(2, "0"))
        else:
            return None
    elif text.isdigit():
        cents = int(text) * 100
    else:
        return None
    return -cents if negative else cents


def format_cpf(value):
    digits = _only_digits(value)
    if len(digits) != 11:
        return str(value or "")
    return f"{digits[:3]}.{digits[3:6]}.{digits[6:9]}-{digits[9:]}"


def format_cnpj(value):
    cnpj = _clean_cnpj(value)
    if len(cnpj) != 14:
        return str(value or "")
    return f"{cnpj[:2]}.{cnpj[2:5]}.{cnpj[5:8]}/{cnpj[8:12]}-{cnpj[12:]}"


def format_cep(value):
    digits = _only_digits(value)
    if len(digits) != 8:
        return str(value or "")
    return f"{digits[:5]}-{digits[5:]}"


def format_money(cents):
    if cents is None or cents == "":
        return ""
    cents = int(cents)
    sign = "-" if cents < 0 else ""
    reais, centavos = divmod(abs(cents), 100)
    grouped = f"{reais:,}".replace(",", ".")
    return f"{sign}R$ {grouped},{centavos:02d}"


def format_mask_value(field_type, value):
    if value is None or value == "":
        return value
    return {
        "cpf": format_cpf,
        "cnpj": format_cnpj,
        "cep": format_cep,
        "money": format_money,
    }.get(field_type, lambda v: v)(value)
'''

_APP_DB = '''

def get_db():
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA busy_timeout=10000")
    con.execute("PRAGMA foreign_keys=ON")
    return con


def _q(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def _column_sql(field):
    types = {"number": "REAL", "checkbox": "INTEGER", "relation": "INTEGER", "money": "INTEGER"}
    sql = f"{_q(field['name'])} {types.get(field['type'], 'TEXT')}"
    if field["type"] == "relation" and field.get("relationEntity"):
        action = {"restrict": "RESTRICT", "cascade": "CASCADE",
                  "set_null": "SET NULL"}[field.get("onDelete", "restrict")]
        sql += f" REFERENCES {_q(field['relationEntity'])}(id) ON DELETE {action}"
    return sql


def _create_entity_tables(con):
    for entity in ENTITIES.values():
        columns = ["id INTEGER PRIMARY KEY AUTOINCREMENT"]
        columns += [_column_sql(f) for f in entity["fields"] if f["type"] != "m2m"]
        columns += ["created_at TEXT DEFAULT CURRENT_TIMESTAMP",
                    "updated_at TEXT DEFAULT CURRENT_TIMESTAMP"]
        con.execute(f"CREATE TABLE IF NOT EXISTS {_q(entity['name'])} ({', '.join(columns)})")
        existing = {row[1] for row in con.execute(f"PRAGMA table_info({_q(entity['name'])})")}
        for field in entity["fields"]:
            if field["type"] != "m2m" and field["name"] not in existing:
                # Migração aditiva: coluna nova entra sem apagar dados.
                con.execute(f"ALTER TABLE {_q(entity['name'])} ADD COLUMN {_column_sql(field)}")
        for stamp in ("created_at", "updated_at"):
            if stamp not in existing:
                con.execute(f"ALTER TABLE {_q(entity['name'])} ADD COLUMN {stamp} TEXT")
        for field in entity["fields"]:
            if field.get("unique"):
                try:
                    con.execute(
                        f"CREATE UNIQUE INDEX IF NOT EXISTS "
                        f"{_q('ux_' + entity['name'] + '_' + field['name'])} "
                        f"ON {_q(entity['name'])} ({_q(field['name'])}) "
                        f"WHERE {_q(field['name'])} IS NOT NULL")
                except sqlite3.IntegrityError:
                    # Dados antigos duplicados: não derruba o app; corrija e reinicie.
                    pass
        if len(entity.get("uniqueTogether") or []) >= 2:
            cols = ", ".join(_q(c) for c in entity["uniqueTogether"])
            try:
                con.execute(
                    f"CREATE UNIQUE INDEX IF NOT EXISTS "
                    f"{_q('ux_' + entity['name'] + '_pair')} "
                    f"ON {_q(entity['name'])} ({cols})")
            except sqlite3.IntegrityError:
                pass
        for field in entity["fields"]:
            if field["type"] == "m2m" and field.get("junction") and field.get("relationEntity"):
                con.execute(
                    f"CREATE TABLE IF NOT EXISTS {_q(field['junction'])} ("
                    "id INTEGER PRIMARY KEY AUTOINCREMENT, "
                    f"source_id INTEGER NOT NULL REFERENCES {_q(entity['name'])}(id) ON DELETE CASCADE, "
                    f"target_id INTEGER NOT NULL REFERENCES {_q(field['relationEntity'])}(id) ON DELETE CASCADE, "
                    "created_at TEXT DEFAULT CURRENT_TIMESTAMP, "
                    "UNIQUE(source_id, target_id))")


def init_db():
    con = get_db()
    try:
        con.execute("""CREATE TABLE IF NOT EXISTS submissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            data TEXT NOT NULL,
            created_at TEXT DEFAULT CURRENT_TIMESTAMP
        )""")
        _create_entity_tables(con)
        con.commit()
    finally:
        con.close()


def save_submission(data):
    con = get_db()
    try:
        con.execute("INSERT INTO submissions (data) VALUES (?)",
                    (json.dumps(data, ensure_ascii=False),))
        con.commit()
    finally:
        con.close()


# Também funciona sob Gunicorn/WSGI, não só com `python app.py`.
init_db()
'''

_APP_NODB = '''

def save_submission(data):
    safe = {k: ("[protegido]" if FIELDS.get(k, {}).get("sensitive") and v else v)
            for k, v in data.items()}
    print("Novo envio:", json.dumps(safe, ensure_ascii=False))
'''

_APP_ROUTE = '''

def _validate_values(fields, existing=None):
    """Valida formulário principal ou entidade; retorna (data, errors, to_save)."""
    existing = existing or {}
    data, errors, to_save = {}, {}, []
    for name, f in fields.items():
        label, kind, ftype = f["label"], f["kind"], f["type"]
        value = None
        if kind == "hidden":
            value = f.get("default") or None
        elif kind == "relation":
            raw = request.form.get(name, "").strip()
            if raw:
                try:
                    value = int(raw)
                except ValueError:
                    errors[name] = f"Opção inválida em «{label}»."
                else:
                    target = f.get("relationEntity")
                    if target in ENTITIES:
                        con = get_db()
                        try:
                            found = con.execute(
                                f"SELECT 1 FROM {_q(target)} WHERE id = ?",
                                (value,)).fetchone()
                        finally:
                            con.close()
                        if not found:
                            errors[name] = f"Registro relacionado não encontrado em «{label}»."
        elif kind == "m2m":
            raw_values = request.form.getlist(name)
            try:
                value = sorted({int(v) for v in raw_values if str(v).strip()})
            except ValueError:
                value = []
                errors[name] = f"Opção inválida em «{label}»."
            else:
                target = f.get("relationEntity")
                if value and target in ENTITIES:
                    marks = ", ".join("?" for _ in value)
                    con = get_db()
                    try:
                        found = con.execute(
                            f"SELECT COUNT(*) FROM {_q(target)} WHERE id IN ({marks})",
                            value).fetchone()[0]
                    finally:
                        con.close()
                    if found != len(value):
                        errors[name] = f"Registro relacionado não encontrado em «{label}»."
        elif kind == "file":
            up = request.files.get(name)
            value = existing.get(name)
            if up and up.filename:
                safe = secure_filename(up.filename)
                ext = safe.rsplit(".", 1)[-1].lower() if "." in safe else ""
                if not safe or ext not in ALLOWED_EXT or not valid_file_signature(up, ext):
                    errors[name] = f"Arquivo inválido em «{label}»."
                else:
                    value = f"{uuid.uuid4().hex[:8]}_{safe}"
                    to_save.append((up, value))
        elif kind == "bool":
            value = request.form.get(name) == "on"
        else:
            value = request.form.get(name, "").strip()
            if ftype == "password" and not value and existing.get(name):
                value = existing[name]
            elif value and ftype == "cpf":
                if _valid_cpf(value):
                    value = _only_digits(value)
                else:
                    errors[name] = f"Informe um CPF válido em «{label}»."
            elif value and ftype == "cnpj":
                if _valid_cnpj(value):
                    value = _clean_cnpj(value)
                else:
                    errors[name] = f"Informe um CNPJ válido em «{label}»."
            elif value and ftype == "cep":
                digits = _only_digits(value)
                if len(digits) == 8:
                    value = digits
                else:
                    errors[name] = f"Informe um CEP válido em «{label}»."
            elif value and ftype == "money":
                cents = _parse_money_cents(value)
                if cents is None:
                    errors[name] = f"Informe um valor monetário válido em «{label}»."
                elif f["min"] != "" and cents < round(float(f["min"]) * 100):
                    errors[name] = f"«{label}» deve ser pelo menos {format_money(round(float(f['min']) * 100))}."
                elif f["max"] != "" and cents > round(float(f["max"]) * 100):
                    errors[name] = f"«{label}» deve ser no máximo {format_money(round(float(f['max']) * 100))}."
                else:
                    value = cents
            elif value and f["choices"] and value not in f["choices"]:
                errors[name] = f"Opção inválida em «{label}»."
            elif value and f["minLength"] and len(value) < f["minLength"]:
                errors[name] = f"«{label}» precisa de pelo menos {f['minLength']} caracteres."
            elif value and f["maxLength"] and len(value) > f["maxLength"]:
                errors[name] = f"«{label}» aceita no máximo {f['maxLength']} caracteres."
            elif value and ftype == "email" and not re.fullmatch(r"[^@\\s]+@[^@\\s]+\\.[^@\\s]+", value):
                errors[name] = f"Informe um e-mail válido em «{label}»."
            elif value and ftype == "url":
                parsed = urlparse(value)
                if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                    errors[name] = f"Informe uma URL http(s) válida em «{label}»."
            elif value and ftype == "tel":
                digits = re.sub(r"\\D", "", value)
                if not re.fullmatch(r"[+()\\-\\s\\d]+", value) or not 8 <= len(digits) <= 15:
                    errors[name] = f"Informe um telefone válido em «{label}»."
            elif value and ftype == "number":
                try:
                    number = float(value.replace(",", "."))
                    if not math.isfinite(number):
                        raise ValueError
                    if f["min"] != "" and number < float(f["min"]):
                        errors[name] = f"«{label}» deve ser pelo menos {f['min']}."
                    elif f["max"] != "" and number > float(f["max"]):
                        errors[name] = f"«{label}» deve ser no máximo {f['max']}."
                    else:
                        value = int(number) if number.is_integer() else number
                except ValueError:
                    errors[name] = f"Informe um número válido em «{label}»."
            elif value and ftype == "date":
                try:
                    parsed_date = date.fromisoformat(value)
                    if f["min"] and parsed_date < date.fromisoformat(f["min"]):
                        errors[name] = f"«{label}» deve ser a partir de {f['min']}."
                    elif f["max"] and parsed_date > date.fromisoformat(f["max"]):
                        errors[name] = f"«{label}» deve ser até {f['max']}."
                except ValueError:
                    errors[name] = f"Informe uma data válida em «{label}»."
            if ftype == "password" and value and value != existing.get(name) and name not in errors:
                value = generate_password_hash(value)
            if value == "":
                value = None
        if f["required"] and not value and name not in errors:
            errors[name] = f"O campo «{label}» é obrigatório."
        data[name] = value
    return data, errors, to_save


def _save_uploads(to_save):
    saved_paths = []
    try:
        if to_save:
            os.makedirs(UPLOAD_DIR, exist_ok=True)
            for up, fname in to_save:
                path = os.path.join(UPLOAD_DIR, fname)
                up.save(path)
                saved_paths.append(path)
    except Exception:
        _remove_uploads(saved_paths)
        raise
    return saved_paths


def _remove_uploads(paths):
    for path in paths:
        try:
            os.remove(path)
        except OSError:
            pass


@app.route("/", methods=["GET", "POST"])
def index():
    if request.method == "GET":
        return render_template("index.html", form={}, errors={}, navigators=_navigators(), dashboard_counts=_dashboard_counts())

    validate_csrf()
    data, errors, to_save = _validate_values(FIELDS)
    if errors:
        flash("Confira os campos destacados e tente novamente.", "danger")
        return render_template("index.html", form=request.form, errors=errors, navigators=_navigators(), dashboard_counts=_dashboard_counts()), 400

    saved_paths = []
    try:
        saved_paths = _save_uploads(to_save)
        save_submission(data)
    except Exception:
        _remove_uploads(saved_paths)
        app.logger.exception("Falha ao salvar envio")
        flash("Não foi possível salvar o envio. Tente novamente.", "danger")
        return render_template("index.html", form=request.form, errors={}, navigators=_navigators(), dashboard_counts=_dashboard_counts()), 500
    flash("Enviado com sucesso!", "success")
    return redirect(url_for("index"))
'''

_APP_SUBS = '''

def admin_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        password = os.environ.get("ADMIN_PASSWORD", "")
        if not password:
            # Sem senha configurada, a área administrativa só existe localmente.
            if request.remote_addr in {"127.0.0.1", "::1"}:
                return view(*args, **kwargs)
            return Response(
                "Defina ADMIN_PASSWORD no ambiente para liberar esta área.",
                status=503, mimetype="text/plain")
        auth = request.authorization
        user_ok = bool(auth) and secrets.compare_digest(
            auth.username or "", os.environ.get("ADMIN_USER", "admin"))
        pass_ok = bool(auth) and secrets.compare_digest(auth.password or "", password)
        if not (user_ok and pass_ok):
            return Response("Autenticação necessária.", status=401,
                            headers={"WWW-Authenticate": 'Basic realm="Envios"'})
        return view(*args, **kwargs)
    return wrapped


def _masked(data):
    return {k: ("••••••" if FIELDS.get(k, {}).get("sensitive") and v
                else format_mask_value(FIELDS.get(k, {}).get("type"), v))
            for k, v in data.items()}


def _cell(v, sensitive=False):
    # Evita "CSV injection" ao abrir no Excel/Sheets, inclusive com espaços antes.
    if v is None:
        return ""
    if sensitive and v:
        return "[protegido]"
    if isinstance(v, bool):
        return "Sim" if v else "Não"
    s = str(v)
    if s.startswith("-R$"):
        return s
    return "'" + s if s.lstrip(" \\t\\r\\n")[:1] in ("=", "+", "-", "@") else s


@app.route("/submissions")
@admin_required
def submissions():
    q = request.args.get("q", "").strip()[:100]
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    per_page = 50
    where, params = "", []
    if q:
        escaped = q.replace("\\\\", "\\\\\\\\").replace("%", "\\\\%").replace("_", "\\\\_")
        where = "WHERE data LIKE ? ESCAPE '\\\\'"
        params.append(f"%{escaped}%")
    con = get_db()
    try:
        total = con.execute(f"SELECT COUNT(*) FROM submissions {where}", params).fetchone()[0]
        pages = max(1, math.ceil(total / per_page))
        page = min(page, pages)
        rows = con.execute(
            f"SELECT * FROM submissions {where} ORDER BY id DESC LIMIT ? OFFSET ?",
            params + [per_page, (page - 1) * per_page]).fetchall()
    finally:
        con.close()
    items = []
    for r in rows:
        try:
            parsed = json.loads(r["data"])
        except (TypeError, json.JSONDecodeError):
            parsed = {"dados": "[registro inválido]"}
        items.append((r["id"], _masked(parsed), r["created_at"]))
    return render_template("submissions.html", items=items, total=total,
                           page=page, pages=pages, q=q)


@app.route("/submissions.csv")
@admin_required
def export_csv():
    con = get_db()
    try:
        rows = con.execute("SELECT * FROM submissions ORDER BY id").fetchall()
    finally:
        con.close()
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["id", "created_at"] + list(FIELDS))
    for r in rows:
        try:
            d = json.loads(r["data"])
        except (TypeError, json.JSONDecodeError):
            d = {}
        w.writerow([r["id"], r["created_at"]] + [
            _cell(format_mask_value(FIELDS[k].get("type"), d.get(k)),
                  FIELDS[k].get("sensitive")) for k in FIELDS])
    return Response("\\ufeff" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=envios.csv"})


@app.route("/submissions/<int:sid>/delete", methods=["POST"])
@admin_required
def delete_submission(sid):
    validate_csrf()
    con = get_db()
    try:
        cursor = con.execute("DELETE FROM submissions WHERE id = ?", (sid,))
        con.commit()
        deleted = cursor.rowcount
    finally:
        con.close()
    flash("Envio excluído." if deleted else "Envio não encontrado.",
          "warning" if deleted else "danger")
    return redirect(url_for("submissions"))
'''

_APP_ENTITIES = '''

# ---------------------------------------------------------------------
# CRUD relacional das entidades
# ---------------------------------------------------------------------
def _entity_or_404(entity_name):
    entity = ENTITIES.get(entity_name)
    if not entity:
        abort(404)
    return entity


def _entity_fields(entity):
    return {f["name"]: f for f in entity["fields"]}


def _relation_label_expr(field):
    target = ENTITIES.get(field.get("relationEntity") or "")
    if not target:
        return "NULL"
    alias = "r_" + field["name"]
    display = target.get("displayField") or ""
    display_field = _entity_fields(target).get(display)
    if display_field and display_field["type"] not in {"relation", "m2m", "password", "file"}:
        return f"COALESCE(CAST({alias}.{_q(display)} AS TEXT), '#' || {alias}.id)"
    return f"'#' || {alias}.id"


def _entity_select(entity):
    joins, labels = [], []
    for field in entity["fields"]:
        if field["type"] == "relation" and field.get("relationEntity") in ENTITIES:
            alias = "r_" + field["name"]
            joins.append(
                f"LEFT JOIN {_q(field['relationEntity'])} {alias} "
                f"ON {alias}.id = t.{_q(field['name'])}")
            labels.append(f"{_relation_label_expr(field)} AS {_q('__label_' + field['name'])}")
    select = "t.*" + (", " + ", ".join(labels) if labels else "")
    return select, " ".join(joins)


def _display_value(field, value, label=None):
    if value is None or value == "":
        return "—"
    if field["type"] == "password":
        return "••••••"
    if field["type"] == "checkbox":
        return "Sim" if value in (1, True, "on") else "Não"
    if field["type"] == "relation":
        return label or f"#{value}"
    if field["type"] in {"cpf", "cnpj", "cep", "money"}:
        return format_mask_value(field["type"], value)
    return str(value)


def _row_dict(entity, row):
    data = dict(row)
    display = {}
    for field in entity["fields"]:
        display[field["name"]] = _display_value(
            field, data.get(field["name"]), data.get("__label_" + field["name"]))
    data["display"] = display
    return data

def _m2m_attach(entity, records):
    """Preenche ids e rótulos dos campos muitos-para-muitos."""
    m2m_fields = [f for f in entity["fields"] if f["type"] == "m2m"]
    if not m2m_fields or not records:
        return records
    con = get_db()
    try:
        for record in records:
            for field in m2m_fields:
                target = ENTITIES.get(field.get("relationEntity") or "")
                if not target or not field.get("junction"):
                    record[field["name"]] = []
                    record["display"][field["name"]] = "—"
                    continue
                display = target.get("displayField") or ""
                display_field = _entity_fields(target).get(display)
                if display_field and display_field["type"] not in {
                        "relation", "m2m", "password", "file"}:
                    label_expr = f"COALESCE(CAST(tg.{_q(display)} AS TEXT), '#' || tg.id)"
                else:
                    label_expr = "'#' || tg.id"
                rows = con.execute(
                    f"SELECT tg.id, {label_expr} AS label FROM {_q(field['junction'])} j "
                    f"JOIN {_q(target['name'])} tg ON tg.id = j.target_id "
                    "WHERE j.source_id = ? ORDER BY label, tg.id",
                    (record["id"],)).fetchall()
                record[field["name"]] = [r["id"] for r in rows]
                record["display"][field["name"]] = (
                    ", ".join(str(r["label"]) for r in rows) if rows else "—")
    finally:
        con.close()
    return records


def _sync_m2m(con, entity, record_id, data):
    for field in entity["fields"]:
        if field["type"] != "m2m" or not field.get("junction"):
            continue
        con.execute(
            f"DELETE FROM {_q(field['junction'])} WHERE source_id = ?", (record_id,))
        for target_id in data.get(field["name"]) or []:
            con.execute(
                f"INSERT OR IGNORE INTO {_q(field['junction'])} (source_id, target_id) "
                "VALUES (?, ?)", (record_id, target_id))


def _fetch_record(entity, record_id):
    select, joins = _entity_select(entity)
    con = get_db()
    try:
        row = con.execute(
            f"SELECT {select} FROM {_q(entity['name'])} t {joins} WHERE t.id = ?",
            (record_id,)).fetchone()
    finally:
        con.close()
    if not row:
        abort(404)
    return _m2m_attach(entity, [_row_dict(entity, row)])[0]


def _relation_options(entity):
    options = {}
    con = get_db()
    try:
        for field in entity["fields"]:
            if field["type"] not in {"relation", "m2m"}:
                continue
            target = ENTITIES.get(field.get("relationEntity") or "")
            if not target:
                options[field["name"]] = []
                continue
            display = target.get("displayField") or ""
            display_field = _entity_fields(target).get(display)
            if display_field and display_field["type"] not in {"relation", "m2m", "password", "file"}:
                rows = con.execute(
                    f"SELECT id, CAST({_q(display)} AS TEXT) AS label "
                    f"FROM {_q(target['name'])} ORDER BY label, id LIMIT 1000").fetchall()
                options[field["name"]] = [
                    (r["id"], r["label"] or f"#{r['id']}") for r in rows]
            else:
                rows = con.execute(
                    f"SELECT id FROM {_q(target['name'])} ORDER BY id LIMIT 1000").fetchall()
                options[field["name"]] = [(r["id"], f"#{r['id']}") for r in rows]
    finally:
        con.close()
    return options


def _entity_form(entity, values, errors, record_id=None, status=200):
    return render_template(
        "entity_form.html", entity=entity, values=values, errors=errors,
        record_id=record_id, relation_options=_relation_options(entity),
        nav=_navigator_state(entity["name"], record_id)), status


def _integrity_message(entity, exc):
    message = str(exc)
    if "UNIQUE constraint failed" in message:
        for field in entity["fields"]:
            if field.get("unique") and f".{field['name']}" in message:
                return f"Já existe um registro com este valor em «{field['label']}»."
        if entity.get("uniqueTogether"):
            labels = ", ".join(
                _entity_fields(entity)[n]["label"]
                for n in entity["uniqueTogether"] if n in _entity_fields(entity))
            return f"Já existe um registro com esta combinação de {labels}."
        return "Já existe um registro com um valor que deve ser único."
    if "FOREIGN KEY constraint failed" in message:
        return "Operação bloqueada por relacionamento existente (ON DELETE RESTRICT)."
    return "Não foi possível salvar por uma restrição do banco de dados."


@app.route("/entities")
@admin_required
def entities_index():
    con = get_db()
    try:
        entities = []
        for entity in ENTITIES.values():
            item = dict(entity)
            item["count"] = con.execute(
                f"SELECT COUNT(*) FROM {_q(entity['name'])}").fetchone()[0]
            entities.append(item)
    finally:
        con.close()
    return render_template("entities.html", entities=entities)


@app.route("/entities/<entity_name>")
@admin_required
def entity_list(entity_name):
    entity = _entity_or_404(entity_name)
    q = request.args.get("q", "").strip()[:100]
    try:
        page = max(1, int(request.args.get("page", 1)))
    except ValueError:
        page = 1
    per_page = 20
    fields = _entity_fields(entity)
    sort = request.args.get("sort", "id")
    if sort not in fields and sort not in {"id", "created_at", "updated_at"}:
        sort = "id"
    direction = "asc" if request.args.get("dir") == "asc" else "desc"
    select, joins = _entity_select(entity)
    filter_field = request.args.get("filter_field", "")
    filter_value = request.args.get("filter_value", "")
    filter_label = ""
    conditions_filter, params_filter = [], []
    field_meta = fields.get(filter_field)
    if field_meta and field_meta["type"] == "relation" and filter_value.isdigit():
        filter_label = field_meta["label"]
        conditions_filter.append(f"t.{_q(filter_field)} = ?")
        params_filter.append(int(filter_value))
    else:
        filter_field = filter_value = ""
    where, params = "", []
    if q:
        escaped = q.replace("\\\\", "\\\\\\\\").replace("%", "\\\\%").replace("_", "\\\\_")
        conditions = []
        for field in entity["fields"]:
            if field["type"] in {"password", "file"}:
                continue
            if field["type"] == "relation":
                conditions.append(f"{_relation_label_expr(field)} LIKE ? ESCAPE '\\\\'")
                params.append(f"%{escaped}%")
            elif field["type"] == "m2m":
                target = ENTITIES.get(field.get("relationEntity") or "")
                if target and field.get("junction"):
                    display = target.get("displayField") or ""
                    display_field = _entity_fields(target).get(display)
                    if display_field and display_field["type"] not in {"relation", "m2m", "password", "file"}:
                        label_expr = f"CAST(tg.{_q(display)} AS TEXT)"
                    else:
                        label_expr = "CAST(tg.id AS TEXT)"
                    conditions.append(
                        f"EXISTS (SELECT 1 FROM {_q(field['junction'])} j "
                        f"JOIN {_q(target['name'])} tg ON tg.id = j.target_id "
                        f"WHERE j.source_id = t.id AND {label_expr} LIKE ? ESCAPE '\\\\')")
                    params.append(f"%{escaped}%")
            elif field["type"] in {"cpf", "cnpj", "cep"}:
                cleaned = re.sub(r"[^A-Z0-9]", "", q.upper())
                conditions.append(f"CAST(t.{_q(field['name'])} AS TEXT) LIKE ?")
                params.append(f"%{cleaned}%")
            elif field["type"] == "money":
                cents = _parse_money_cents(q)
                if cents is None:
                    conditions.append("1 = 0")
                else:
                    conditions.append(f"t.{_q(field['name'])} = ?")
                    params.append(cents)
            else:
                conditions.append(f"CAST(t.{_q(field['name'])} AS TEXT) LIKE ? ESCAPE '\\\\'")
                params.append(f"%{escaped}%")
        if conditions:
            where = "WHERE (" + " OR ".join(conditions) + ")"
    if conditions_filter:
        where = (where + " AND " if where else "WHERE ") + " AND ".join(conditions_filter)
        params = params + params_filter
    if sort in fields and fields[sort]["type"] == "relation":
        order = f"{_q('__label_' + sort)} {direction.upper()}, t.id DESC"
    elif sort in fields and fields[sort]["type"] == "m2m":
        order = f"t.id {direction.upper()}"
    elif sort in fields:
        order = f"t.{_q(sort)} {direction.upper()}, t.id DESC"
    else:
        order = f"t.{_q(sort)} {direction.upper()}"
    con = get_db()
    try:
        total = con.execute(
            f"SELECT COUNT(*) FROM {_q(entity['name'])} t {joins} {where}",
            params).fetchone()[0]
        pages = max(1, math.ceil(total / per_page))
        page = min(page, pages)
        rows = con.execute(
            f"SELECT {select} FROM {_q(entity['name'])} t {joins} {where} "
            f"ORDER BY {order} LIMIT ? OFFSET ?",
            params + [per_page, (page - 1) * per_page]).fetchall()
    finally:
        con.close()
    columns = [f for f in entity["fields"] if f.get("showInList")] or entity["fields"][:4]
    return render_template(
        "entity_list.html", entity=entity, columns=columns,
        rows=_m2m_attach(entity, [_row_dict(entity, r) for r in rows]), total=total,
        page=page, pages=pages, q=q, sort=sort, direction=direction,
        filter_field=filter_field, filter_value=filter_value,
        filter_label=filter_label)


@app.route("/entities/<entity_name>/new", methods=["GET", "POST"])
@admin_required
def entity_new(entity_name):
    entity = _entity_or_404(entity_name)
    if request.method == "GET":
        values = {}
        for field in entity["fields"]:
            if field["type"] == "relation" and request.args.get(field["name"], "").isdigit():
                values[field["name"]] = int(request.args[field["name"]])
        return _entity_form(entity, values, {})
    validate_csrf()
    data, errors, to_save = _validate_values(_entity_fields(entity))
    if errors:
        flash("Confira os campos destacados e tente novamente.", "danger")
        return _entity_form(entity, request.form, errors, status=400)
    saved_paths = []
    try:
        saved_paths = _save_uploads(to_save)
        names = [f["name"] for f in entity["fields"] if f["type"] != "m2m"]
        values = [int(data[n]) if _entity_fields(entity)[n]["type"] == "checkbox" else data[n]
                  for n in names]
        con = get_db()
        try:
            cursor = con.execute(
                f"INSERT INTO {_q(entity['name'])} "
                f"({', '.join(_q(n) for n in names)}) "
                f"VALUES ({', '.join('?' for _ in names)})", values)
            record_id = cursor.lastrowid
            _sync_m2m(con, entity, record_id, data)
            con.commit()
        finally:
            con.close()
    except sqlite3.IntegrityError as exc:
        _remove_uploads(saved_paths)
        flash(_integrity_message(entity, exc), "danger")
        return _entity_form(entity, request.form, {}, status=409)
    except Exception:
        _remove_uploads(saved_paths)
        app.logger.exception("Falha ao criar registro")
        flash("Não foi possível salvar o registro.", "danger")
        return _entity_form(entity, request.form, {}, status=500)
    flash("Registro criado com sucesso!", "success")
    return redirect(url_for("entity_detail", entity_name=entity_name, record_id=record_id))


@app.route("/entities/<entity_name>/<int:record_id>")
@admin_required
def entity_detail(entity_name, record_id):
    entity = _entity_or_404(entity_name)
    row = _fetch_record(entity, record_id)
    children = []
    con = get_db()
    try:
        for child in ENTITIES.values():
            for field in child["fields"]:
                if field["type"] == "relation" and field.get("relationEntity") == entity_name:
                    stats = con.execute(
                        f"SELECT COUNT(*), MIN(id), MAX(id) FROM {_q(child['name'])} "
                        f"WHERE {_q(field['name'])} = ?", (record_id,)).fetchone()
                    children.append({"entity": child, "field": field,
                                     "count": stats[0], "first_id": stats[1],
                                     "last_id": stats[2]})
    finally:
        con.close()
    return render_template("entity_detail.html", entity=entity, row=row,
                           nav=_navigator_state(entity_name, record_id),
                           children=children)


@app.route("/entities/<entity_name>/<int:record_id>/edit", methods=["GET", "POST"])
@admin_required
def entity_edit(entity_name, record_id):
    entity = _entity_or_404(entity_name)
    existing = _fetch_record(entity, record_id)
    if request.method == "GET":
        return _entity_form(entity, existing, {}, record_id=record_id)
    validate_csrf()
    data, errors, to_save = _validate_values(_entity_fields(entity), existing=existing)
    if errors:
        flash("Confira os campos destacados e tente novamente.", "danger")
        return _entity_form(entity, request.form, errors, record_id=record_id, status=400)
    saved_paths = []
    try:
        saved_paths = _save_uploads(to_save)
        names = [f["name"] for f in entity["fields"] if f["type"] != "m2m"]
        values = [int(data[n]) if _entity_fields(entity)[n]["type"] == "checkbox" else data[n]
                  for n in names]
        con = get_db()
        try:
            con.execute(
                f"UPDATE {_q(entity['name'])} SET "
                + ", ".join(f"{_q(n)} = ?" for n in names)
                + ", updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                values + [record_id])
            _sync_m2m(con, entity, record_id, data)
            con.commit()
        finally:
            con.close()
    except sqlite3.IntegrityError as exc:
        _remove_uploads(saved_paths)
        flash(_integrity_message(entity, exc), "danger")
        return _entity_form(entity, request.form, {}, record_id=record_id, status=409)
    except Exception:
        _remove_uploads(saved_paths)
        app.logger.exception("Falha ao atualizar registro")
        flash("Não foi possível salvar o registro.", "danger")
        return _entity_form(entity, request.form, {}, record_id=record_id, status=500)
    for field in entity["fields"]:
        if field["type"] == "file" and existing.get(field["name"]) and data.get(field["name"]) != existing[field["name"]]:
            _remove_uploads([os.path.join(UPLOAD_DIR, existing[field["name"]])])
    flash("Registro atualizado com sucesso!", "success")
    return redirect(url_for("entity_detail", entity_name=entity_name, record_id=record_id))


@app.route("/entities/<entity_name>/<int:record_id>/delete", methods=["POST"])
@admin_required
def entity_delete(entity_name, record_id):
    entity = _entity_or_404(entity_name)
    validate_csrf()
    existing = _fetch_record(entity, record_id)
    con = get_db()
    try:
        con.execute(f"DELETE FROM {_q(entity['name'])} WHERE id = ?", (record_id,))
        con.commit()
    except sqlite3.IntegrityError as exc:
        flash(_integrity_message(entity, exc), "danger")
        return redirect(url_for("entity_detail", entity_name=entity_name, record_id=record_id))
    finally:
        con.close()
    for field in entity["fields"]:
        if field["type"] == "file" and existing.get(field["name"]):
            _remove_uploads([os.path.join(UPLOAD_DIR, existing[field["name"]])])
    flash("Registro excluído.", "warning")
    return redirect(url_for("entity_list", entity_name=entity_name))


@app.route("/entities/<entity_name>.csv")
@admin_required
def entity_export_csv(entity_name):
    entity = _entity_or_404(entity_name)
    select, joins = _entity_select(entity)
    con = get_db()
    try:
        rows = con.execute(
            f"SELECT {select} FROM {_q(entity['name'])} t {joins} ORDER BY t.id").fetchall()
    finally:
        con.close()
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["id", "created_at", "updated_at"] + [f["name"] for f in entity["fields"]])
    for data in _m2m_attach(entity, [_row_dict(entity, r) for r in rows]):
        writer.writerow(
            [data["id"], data["created_at"], data["updated_at"]] +
            [_cell(data["display"][f["name"]], f["type"] == "password")
             for f in entity["fields"]])
    return Response(
        "\\ufeff" + out.getvalue(), mimetype="text/csv",
        headers={"Content-Disposition": f"attachment; filename={entity_name}.csv"})
'''



_APP_DASHBOARD = '''

# ---------------------------------------------------------------------
# Dashboard com gráficos (sem biblioteca externa)
# ---------------------------------------------------------------------
def _dashboard_days():
    try:
        days = int(request.args.get("days", 14))
    except ValueError:
        days = 14
    return days if days in {7, 14, 30, 90} else 14


def _format_number(value):
    if value is None:
        return "—"
    number = float(value)
    text = f"{number:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return text[:-3] if text.endswith(",00") else text


def _dashboard_data(days=14):
    con = get_db()
    try:
        submissions = con.execute("SELECT COUNT(*) FROM submissions").fetchone()[0]
        entity_cards = []
        total_records = 0
        today = con.execute(
            "SELECT COUNT(*) FROM submissions "
            "WHERE date(created_at, '-3 hours') = date('now', '-3 hours')").fetchone()[0]
        period = con.execute(
            "SELECT COUNT(*) FROM submissions "
            "WHERE date(created_at, '-3 hours') >= date('now', '-3 hours', ?)",
            (f"-{days - 1} days",)).fetchone()[0]
        counts_by_date = {}
        for row in con.execute(
                "SELECT date(created_at, '-3 hours') AS d, COUNT(*) AS c FROM submissions "
                "WHERE date(created_at, '-3 hours') >= date('now', '-3 hours', ?) GROUP BY d",
                (f"-{days - 1} days",)):
            counts_by_date[row["d"]] = counts_by_date.get(row["d"], 0) + row["c"]

        recent = []
        numeric = []
        distributions = []
        for entity in ENTITIES.values():
            count = con.execute(
                f"SELECT COUNT(*) FROM {_q(entity['name'])}").fetchone()[0]
            total_records += count
            today += con.execute(
                f"SELECT COUNT(*) FROM {_q(entity['name'])} "
                "WHERE date(created_at, '-3 hours') = date('now', '-3 hours')").fetchone()[0]
            period += con.execute(
                f"SELECT COUNT(*) FROM {_q(entity['name'])} "
                "WHERE date(created_at, '-3 hours') >= date('now', '-3 hours', ?)",
                (f"-{days - 1} days",)).fetchone()[0]
            for row in con.execute(
                    f"SELECT date(created_at, '-3 hours') AS d, COUNT(*) AS c "
                    f"FROM {_q(entity['name'])} "
                    "WHERE date(created_at, '-3 hours') >= date('now', '-3 hours', ?) GROUP BY d",
                    (f"-{days - 1} days",)):
                counts_by_date[row["d"]] = counts_by_date.get(row["d"], 0) + row["c"]

            display = entity.get("displayField") or ""
            display_field = _entity_fields(entity).get(display)
            if display_field and display_field["type"] not in {
                    "relation", "m2m", "password", "file"}:
                label_expr = f"COALESCE(CAST({_q(display)} AS TEXT), '#' || id)"
            else:
                label_expr = "'#' || id"
            last = con.execute(
                f"SELECT id, {label_expr} AS label, created_at FROM {_q(entity['name'])} "
                "ORDER BY id DESC LIMIT 1").fetchone()
            entity_cards.append({
                "entity": {"name": entity["name"], "label": entity["label"]},
                "count": count,
                "last_label": last["label"] if last else "",
                "last_date": last["created_at"] if last else "",
            })
            for row in con.execute(
                    f"SELECT id, {label_expr} AS label, created_at FROM {_q(entity['name'])} "
                    "ORDER BY created_at DESC, id DESC LIMIT 10"):
                recent.append({
                    "entity_name": entity["name"], "entity_label": entity["label"],
                    "record_id": row["id"], "label": row["label"],
                    "created_at": row["created_at"] or ""})

            for field in entity["fields"]:
                if field["type"] in {"number", "money"} and len(numeric) < 8:
                    stats = con.execute(
                        f"SELECT COUNT({_q(field['name'])}), SUM({_q(field['name'])}), "
                        f"AVG({_q(field['name'])}), MIN({_q(field['name'])}), "
                        f"MAX({_q(field['name'])}) FROM {_q(entity['name'])}").fetchone()
                    if stats[0]:
                        fmt = format_money if field["type"] == "money" else _format_number
                        numeric.append({
                            "entity_label": entity["label"],
                            "field_label": field["label"],
                            "total": fmt(round(stats[1])) if field["type"] == "money" else fmt(stats[1]),
                            "average": fmt(round(stats[2])) if field["type"] == "money" else fmt(stats[2]),
                            "minimum": fmt(stats[3]), "maximum": fmt(stats[4])})
                if len(distributions) >= 6:
                    continue
                items = []
                if field["type"] in {"select", "radio"}:
                    items = [(r[0] or "—", r[1]) for r in con.execute(
                        f"SELECT {_q(field['name'])}, COUNT(*) FROM {_q(entity['name'])} "
                        f"GROUP BY {_q(field['name'])} ORDER BY COUNT(*) DESC LIMIT 8")]
                elif field["type"] == "checkbox":
                    items = [("Sim" if r[0] else "Não", r[1]) for r in con.execute(
                        f"SELECT {_q(field['name'])}, COUNT(*) FROM {_q(entity['name'])} "
                        f"GROUP BY {_q(field['name'])} ORDER BY COUNT(*) DESC")]
                elif field["type"] == "relation" and field.get("relationEntity") in ENTITIES:
                    target = ENTITIES[field["relationEntity"]]
                    t_display = target.get("displayField") or ""
                    t_field = _entity_fields(target).get(t_display)
                    if t_field and t_field["type"] not in {"relation", "m2m", "password", "file"}:
                        label = f"COALESCE(CAST(tg.{_q(t_display)} AS TEXT), '#' || tg.id)"
                    else:
                        label = "'#' || tg.id"
                    items = [(r[0], r[1]) for r in con.execute(
                        f"SELECT {label}, COUNT(*) FROM {_q(entity['name'])} t "
                        f"JOIN {_q(target['name'])} tg ON tg.id = t.{_q(field['name'])} "
                        "GROUP BY tg.id ORDER BY COUNT(*) DESC LIMIT 8")]
                elif field["type"] == "m2m" and field.get("junction") and field.get("relationEntity") in ENTITIES:
                    target = ENTITIES[field["relationEntity"]]
                    t_display = target.get("displayField") or ""
                    t_field = _entity_fields(target).get(t_display)
                    if t_field and t_field["type"] not in {"relation", "m2m", "password", "file"}:
                        label = f"COALESCE(CAST(tg.{_q(t_display)} AS TEXT), '#' || tg.id)"
                    else:
                        label = "'#' || tg.id"
                    items = [(r[0], r[1]) for r in con.execute(
                        f"SELECT {label}, COUNT(*) FROM {_q(field['junction'])} j "
                        f"JOIN {_q(target['name'])} tg ON tg.id = j.target_id "
                        "GROUP BY tg.id ORDER BY COUNT(*) DESC LIMIT 8")]
                items = [(str(label), int(total)) for label, total in items if total]
                if items:
                    base = sum(total for _label, total in items) or 1
                    distributions.append({
                        "title": f"{entity['label']} por {field['label']}",
                        "items": [{"label": label, "count": total,
                                   "percent": round(total * 100 / base)}
                                  for label, total in items]})
    finally:
        con.close()

    max_count = max([c["count"] for c in entity_cards] or [0]) or 1
    for card in entity_cards:
        card["percent"] = round(card["count"] * 100 / max_count)
    today_local = (datetime.now(timezone.utc) - timedelta(hours=3)).date()
    series = []
    for offset in range(days - 1, -1, -1):
        day = today_local - timedelta(days=offset)
        series.append({"date": day.isoformat(),
                       "label": day.strftime("%d/%m"),
                       "count": counts_by_date.get(day.isoformat(), 0)})
    max_series = max([p["count"] for p in series] or [0]) or 1
    for point in series:
        point["percent"] = round(point["count"] * 100 / max_series) if point["count"] else 0
    recent.sort(key=lambda item: item["created_at"], reverse=True)
    return {
        "days": days,
        "kpis": {"records": total_records, "submissions": submissions,
                 "today": today, "period": period, "entities": len(ENTITIES)},
        "entity_cards": entity_cards, "series": series,
        "numeric": numeric, "distributions": distributions,
        "recent": recent[:10],
    }


@app.route("/dashboard")
@admin_required
def dashboard():
    return render_template("dashboard.html", **_dashboard_data(_dashboard_days()))


@app.route("/dashboard.json")
@admin_required
def dashboard_json():
    return jsonify(_dashboard_data(_dashboard_days()))
'''


def _field_meta(c):
    t, n = c.get("type", ""), c.get("name", "")
    kind = {"checkbox": "bool", "file": "file", "hidden": "hidden",
            "relation": "relation", "m2m": "m2m"}.get(
        t, "choice" if t in ("select", "radio") else "text")
    return {
        "name": n,
        "kind": kind,
        "type": t,
        "label": str(c.get("label") or n),
        "required": bool(c.get("required")),
        "choices": options_of(c) if t in ("select", "radio") else [],
        "min": c.get("min", ""),
        "max": c.get("max", ""),
        "step": c.get("step", "any"),
        "rows": to_int(c.get("rows"), 1, 30, 3),
        "placeholder": clean_text(c.get("placeholder"), TEXT_LIMITS["placeholder"]),
        "help": clean_text(c.get("help"), TEXT_LIMITS["help"]),
        "width": pick(c.get("width"), {"full", "half"}, "full"),
        "autocomplete": pick(c.get("autocomplete"), AUTOCOMPLETE, ""),
        "minLength": to_int(c.get("minLength"), 0, 10000, 0),
        "maxLength": to_int(c.get("maxLength"), 0, 100000, 0),
        "default": clean_text(c.get("value"), TEXT_LIMITS["value"]) if t == "hidden" else "",
        "sensitive": t == "password",
        "unique": bool(c.get("unique")),
        "showInList": bool(c.get("showInList", True)),
        "relationEntity": c.get("relationEntity", ""),
        "onDelete": pick(c.get("onDelete"), ON_DELETE, "restrict"),
    }


def gen_app_py(title, comps, use_sqlite=True, entities=None):
    fields = {}
    for c in comps:
        t, n = c.get("type", ""), c.get("name", "")
        if t not in DATA_TYPES or not n:
            continue
        fields[n] = _field_meta(c)

    entity_meta = {}
    for entity in entities or []:
        entity_meta[entity["name"]] = {
            "name": entity["name"],
            "label": entity["label"],
            "displayField": entity.get("displayField", ""),
            "showNavigator": bool(entity.get("showNavigator", True)),
            "uniqueTogether": entity.get("uniqueTogether", []),
            "fields": [dict(_field_meta(f),
                            junction=(f"{entity['name']}_{f['name']}"
                                      if f["type"] == "m2m" else ""))
                       for f in entity["fields"]],
        }
    doc = re.sub(r'["\\\r\n]+', " ", str(title)).strip() or "App"
    code = (_APP_HEAD.replace("__DOC__", doc)
            .replace("__FIELDS__", repr(fields))
            .replace("__ENTITIES__", repr(entity_meta)))
    code += _APP_DB if use_sqlite else _APP_NODB
    code += _APP_ROUTE
    if use_sqlite:
        code += _APP_SUBS
    if entity_meta:
        code += _APP_ENTITIES
    if use_sqlite:
        code += _APP_DASHBOARD
    code += '\n\nif __name__ == "__main__":\n'
    code += ('    app.run(host=os.environ.get("HOST", "127.0.0.1"), '
             'debug=os.environ.get("FLASK_DEBUG") == "1", '
             'port=int(os.environ.get("PORT", 5000)))\n')
    return code


def gen_requirements():
    return 'Flask>=3.0,<4\ngunicorn>=22; sys_platform != "win32"\n'


def gen_dockerfile():
    return '''FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \\
    PYTHONUNBUFFERED=1 \\
    APP_ENV=production \\
    DATA_DIR=/data \\
    PORT=5000

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
RUN useradd --create-home appuser && mkdir -p /data && chown -R appuser:appuser /app /data
USER appuser
VOLUME ["/data"]
EXPOSE 5000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \\
  CMD python -c "import os,urllib.request; urllib.request.urlopen('http://127.0.0.1:'+os.environ.get('PORT','5000')+'/health', timeout=4)"
# SQLite: 1 worker (escrita serializada) + threads para leitura/concorrência leve.
CMD ["sh", "-c", "gunicorn --workers 1 --threads 4 --timeout 120 --bind 0.0.0.0:${PORT:-5000} app:app"]
'''


def gen_render_yaml(title):
    slug = re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize(
        "NFKD", title).encode("ascii", "ignore").decode().lower()).strip("-") or "app"
    return f'''# Blueprint do Render — revise plano/disco antes de aplicar.
# Disco persistente exige plano pago; sem disco, app.db e uploads são efêmeros.
services:
  - type: web
    name: {slug}
    runtime: python
    plan: starter
    buildCommand: pip install -r requirements.txt
    startCommand: gunicorn --workers 1 --threads 4 --timeout 120 --bind 0.0.0.0:$PORT app:app
    healthCheckPath: /health
    envVars:
      - key: APP_ENV
        value: production
      - key: DATA_DIR
        value: /var/data
      - key: COOKIE_SECURE
        value: "1"
      - key: TRUST_PROXY
        value: "1"
      - key: SECRET_KEY
        generateValue: true
      - key: ADMIN_USER
        value: admin
      - key: ADMIN_PASSWORD
        sync: false
    disk:
      name: data
      mountPath: /var/data
      sizeGB: 1
'''


def gen_docker_compose():
    return '''services:
  app:
    build: .
    ports:
      - "${PORT:-5000}:5000"
    environment:
      APP_ENV: production
      DATA_DIR: /data
      PORT: "5000"
      # Troque antes de subir; nunca versione segredos reais.
      SECRET_KEY: ${SECRET_KEY:?defina SECRET_KEY no ambiente ou .env}
      ADMIN_USER: ${ADMIN_USER:-admin}
      ADMIN_PASSWORD: ${ADMIN_PASSWORD:?defina ADMIN_PASSWORD no ambiente ou .env}
      COOKIE_SECURE: ${COOKIE_SECURE:-0}
      TRUST_PROXY: ${TRUST_PROXY:-0}
    volumes:
      - app-data:/data
    restart: unless-stopped

volumes:
  app-data:
'''


def gen_readme(title, use_sqlite=True, entities=None):
    entity_lines = ""
    if entities:
        names = ", ".join(f"`{e['name']}`" for e in entities)
        entity_lines = (f"- Entidades relacionais: {names}. CRUD em `/entities` "
                        "(lista, busca, ordenação, paginação, detalhe, edição, exclusão e CSV).\n"
                        "- Relações são muitos-para-um com FK no SQLite; `ON DELETE` pode ser "
                        "restrict, cascade ou set_null, conforme o construtor.\n"
                        "- Ao regenerar com campo novo, a coluna é adicionada sem apagar dados "
                        "(migração aditiva). Renomear/remover campo não migra dados automaticamente.\n")
    extra = (entity_lines +
             "- Os envios ficam em `app.db` (SQLite) e podem ser vistos em `/submissions`.\n"
             "- Sem `ADMIN_PASSWORD`, `/submissions` só abre no próprio computador. "
             "Em servidor, defina `ADMIN_USER` e `ADMIN_PASSWORD`.\n"
             if use_sqlite else "- Os envios são apenas impressos no terminal (sem banco), com senhas mascaradas.\n")
    return f'''# {title}

Aplicativo Flask + Bootstrap gerado automaticamente.

## Como rodar

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\\Scripts\\activate
pip install -r requirements.txt
python app.py
```

Abra http://localhost:5000

## Deploy

### Render (Blueprint)

1. Suba esta pasta para um repositório Git e, no Render, crie um **Blueprint** apontando para ele (`render.yaml` já vem pronto).
2. Defina `ADMIN_PASSWORD` quando o Render pedir (`sync: false`); `SECRET_KEY` é gerada pela plataforma.
3. **Persistência:** o blueprint usa disco em `/var/data` (`DATA_DIR`), que exige plano pago. Sem disco, `app.db` e `uploads/` são apagados a cada deploy/restart — serve só para demonstração descartável.
4. Confira `GET /health` após o deploy.

### Docker

```bash
docker build -t meu-app .
docker run --rm -p 5000:5000 -v meu-app-data:/data \
  -e SECRET_KEY="troque-por-um-segredo-longo" \
  -e ADMIN_PASSWORD="troque-esta-senha" meu-app
```

Ou com Compose (defina `SECRET_KEY` e `ADMIN_PASSWORD` no ambiente ou num `.env` local, nunca versionado):

```bash
docker compose up --build
```

### Variáveis importantes

- `APP_ENV=production` — exige `SECRET_KEY` (sem ela o app não sobe).
- `DATA_DIR` — pasta do banco SQLite e dos uploads; aponte para disco persistente/volume.
- `ADMIN_USER` / `ADMIN_PASSWORD` — área administrativa (dashboard, entidades, envios).
- `COOKIE_SECURE=1` atrás de HTTPS; `TRUST_PROXY=1` só atrás de proxy confiável.
- SQLite roda com **1 worker** do Gunicorn (+ threads): escrita serializada, sem lock entre processos. Para alta concorrência de escrita, migre para PostgreSQL.

### Backup

Copie `app.db` (e os arquivos `-wal`/`-shm`, se existirem) e a pasta `uploads/` de dentro de `DATA_DIR`, com o app parado ou usando `sqlite3 app.db ".backup backup.db"`.

## Notas

{extra}- Uploads são salvos em `uploads/` com nome único, extensão e assinatura conferidas.
- Campos de senha são persistidos somente como hash e aparecem mascarados.
- Formulários usam token CSRF; exclusões também.
- Em produção, defina `SECRET_KEY`, `ADMIN_PASSWORD` e, atrás de HTTPS, `COOKIE_SECURE=1`.
  Não use `FLASK_DEBUG=1`. Veja `.env.example`.
'''


# =====================================================================
#  Montagem do projeto
# =====================================================================
def build_files(project):
    canonical, _warnings = validate_project(project)
    title = canonical["name"]
    comps = canonical["components"]
    entities = canonical["entities"]
    use_sqlite = canonical["sqlite"]
    files = {
        "app.py": gen_app_py(title, comps, use_sqlite, entities),
        "templates/base.html": gen_base_html(title, use_sqlite, canonical["theme"], entities),
        "templates/index.html": gen_index_html(title, comps),
        "requirements.txt": gen_requirements(),
        "README.md": gen_readme(title, use_sqlite, entities),
        ".gitignore": ".venv/\n__pycache__/\n*.db\n*.db-wal\n*.db-shm\nuploads/\ndata/\n.env\n",
        ".dockerignore": ".venv\n__pycache__\n*.db\n*.db-wal\n*.db-shm\nuploads\ndata\n.env\n.git\n",
        "Dockerfile": gen_dockerfile(),
        "docker-compose.yml": gen_docker_compose(),
        "render.yaml": gen_render_yaml(title),
        "Procfile": "web: gunicorn --workers 1 --threads 4 --timeout 120 --bind 0.0.0.0:$PORT app:app\n",
        ".env.example": ("APP_ENV=development\n"
                         "SECRET_KEY=troque-por-um-segredo-longo\n"
                         "ADMIN_USER=admin\nADMIN_PASSWORD=<redacted>\n"
                         "COOKIE_SECURE=0\nTRUST_PROXY=0\n"
                         "DATA_DIR=\nHOST=127.0.0.1\nPORT=5000\n"),
    }
    if use_sqlite:
        files["templates/submissions.html"] = gen_submissions_html()
        files["templates/dashboard.html"] = gen_dashboard_html()
    if entities:
        files["templates/entities.html"] = gen_entities_html()
        files["templates/entity_list.html"] = gen_entity_list_html()
        files["templates/entity_detail.html"] = gen_entity_detail_html()
        files["templates/entity_form.html"] = gen_entity_form_html()
    return title, files


def build_zip(project):
    title, files = build_files(project)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for path, content in files.items():
            z.writestr(path, content)
    buf.seek(0)
    ascii_title = unicodedata.normalize("NFKD", title).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-") or "app"
    return buf, f"{slug}.zip"


# =====================================================================
#  Rotas do gerador (API)
# =====================================================================
def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        abort(400, "JSON inválido")
    return data


@app.before_request
def require_generator_token():
    if not GENERATOR_TOKEN or not request.path.startswith("/api/"):
        return None
    if request.path == "/api/health":
        return None
    supplied = request.headers.get("X-Generator-Token", "")
    auth = request.headers.get("Authorization", "")
    if auth.startswith("Bearer "):
        supplied = auth[7:]
    if not secrets.compare_digest(supplied, GENERATOR_TOKEN):
        return jsonify(error="Token do gerador ausente ou inválido"), 401
    return None


@app.after_request
def generator_security_headers(response):
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    if request.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    return response


@app.errorhandler(400)
@app.errorhandler(404)
@app.errorhandler(405)
@app.errorhandler(413)
def api_error(e):
    if request.path.startswith("/api/"):
        return jsonify(error=getattr(e, "description", "requisição inválida")), e.code
    return e


@app.errorhandler(500)
def internal_error(e):
    if request.path.startswith("/api/"):
        return jsonify(error="Erro interno do gerador"), 500
    return e


@app.route("/")
def home():
    page = os.path.join(BASE, "builder.html")
    if os.path.exists(page):
        return send_file(page)
    return jsonify(app="Gerador Flask + Bootstrap", api=[
        "GET /api/health", "GET/POST /api/projects",
        "GET/DELETE /api/projects/<id>", "POST /api/projects/<id>/duplicate",
        "GET /api/projects/<id>/export", "POST /api/validate",
        "POST /api/preview", "POST /api/render", "POST /api/export"])


@app.route("/api/health")
def health():
    with closing(db()) as con:
        con.execute("SELECT 1").fetchone()
    return jsonify(ok=True, version=VERSION)


@app.route("/api/validate", methods=["POST"])
def validate():
    project, warnings = validate_project(body())
    return jsonify(project=project, warnings=warnings)


@app.route("/api/projects", methods=["GET"])
def list_projects():
    with closing(db()) as con:
        rows = con.execute(
            "SELECT id, name, data, created_at, updated_at FROM projects "
            "ORDER BY updated_at DESC").fetchall()
    out = []
    for row in rows:
        try:
            count = len(json.loads(row["data"]).get("components") or [])
        except (TypeError, ValueError, AttributeError):
            count = 0
        out.append({"id": row["id"], "name": row["name"],
                    "created_at": row["created_at"], "updated_at": row["updated_at"],
                    "component_count": count})
    return jsonify(out)


@app.route("/api/projects", methods=["POST"])
def save_project():
    data, warnings = validate_project(body())
    pid = data.get("id") or uuid.uuid4().hex
    data["id"] = pid
    with closing(db()) as con:
        con.execute(
            """INSERT INTO projects (id, name, data) VALUES (?, ?, ?)
               ON CONFLICT(id) DO UPDATE SET name = excluded.name,
                   data = excluded.data, updated_at = CURRENT_TIMESTAMP""",
            (pid, data["name"], json.dumps(data, ensure_ascii=False)))
        con.commit()
    return jsonify(id=pid, name=data["name"], project=data, warnings=warnings)


def _load(pid):
    with closing(db()) as con:
        row = con.execute("SELECT data FROM projects WHERE id = ?", (pid,)).fetchone()
    if not row:
        abort(404)
    return json.loads(row["data"])


@app.route("/api/projects/<pid>", methods=["GET"])
def get_project(pid):
    return jsonify(_load(pid))


@app.route("/api/projects/<pid>", methods=["DELETE"])
def delete_project(pid):
    with closing(db()) as con:
        cursor = con.execute("DELETE FROM projects WHERE id = ?", (pid,))
        con.commit()
        if cursor.rowcount == 0:
            abort(404, "Projeto não encontrado")
    return jsonify(ok=True)


@app.route("/api/projects/<pid>/duplicate", methods=["POST"])
def duplicate_project(pid):
    original, warnings = validate_project(_load(pid))
    copy = dict(original)
    copy["id"] = uuid.uuid4().hex
    copy["name"] = (original["name"] + " (cópia)")[:80]
    with closing(db()) as con:
        con.execute("INSERT INTO projects (id, name, data) VALUES (?, ?, ?)",
                    (copy["id"], copy["name"], json.dumps(copy, ensure_ascii=False)))
        con.commit()
    return jsonify(id=copy["id"], name=copy["name"], project=copy, warnings=warnings), 201


@app.route("/api/preview", methods=["POST"])
def preview():
    data = body()
    _canonical, warnings = validate_project(data)
    title, files = build_files(data)
    return jsonify(name=title, files=files, warnings=warnings)


@app.route("/api/export", methods=["POST"])
def export_posted():
    buf, fname = build_zip(body())
    return send_file(buf, mimetype="application/zip", as_attachment=True, download_name=fname)


@app.route("/api/projects/<pid>/export")
def export_saved(pid):
    buf, fname = build_zip(_load(pid))
    return send_file(buf, mimetype="application/zip", as_attachment=True, download_name=fname)


# =====================================================================
#  Modelos prontos + pré-visualização ao vivo
# =====================================================================
def _f(t, label, **kw):
    return {"type": t, "label": label, "name": safe_name(label, t), **kw}


PRESETS = {
    "contato": {"name": "Fale conosco", "theme": "primary", "sqlite": True, "components": [
        _f("text", "Nome", required=True, width="half"),
        _f("email", "E-mail", required=True, width="half"),
        _f("select", "Assunto", required=True, options="Dúvida\nSugestão\nElogio\nReclamação"),
        _f("textarea", "Mensagem", required=True, rows=5),
        _f("checkbox", "Aceito ser contatado", required=True),
        {"type": "button", "text": "Enviar mensagem", "btnType": "submit", "btnClass": "primary"}]},
    "cadastro": {"name": "Cadastro de cliente", "theme": "success", "sqlite": True, "components": [
        _f("text", "Nome completo", required=True),
        _f("email", "E-mail", required=True, width="half"),
        _f("text", "Telefone", width="half", placeholder="(16) 99999-9999"),
        _f("date", "Nascimento", width="half"),
        _f("select", "Cidade", width="half", options="Franca\nRibeirão Preto\nSão Paulo\nOutra"),
        _f("cpf", "CPF", required=True, width="half"),
        _f("cep", "CEP", width="half", autocomplete="postal-code"),
        _f("password", "Senha", required=True),
        _f("file", "Foto"),
        {"type": "button", "text": "Cadastrar", "btnType": "submit", "btnClass": "success"}]},
    "pesquisa": {"name": "Pesquisa de satisfação", "theme": "info", "sqlite": True, "components": [
        _f("radio", "Como avalia o atendimento?", required=True, options="Ótimo\nBom\nRegular\nRuim"),
        _f("radio", "Recomendaria a empresa?", options="Sim\nTalvez\nNão"),
        _f("textarea", "Comentários", rows=4),
        {"type": "button", "text": "Enviar avaliação", "btnType": "submit", "btnClass": "info"}]},
    "sistema_estoque": {
        "name": "Sistema de estoque", "theme": "dark", "sqlite": True,
        "components": [
            {"type": "heading", "text": "Sistema de estoque", "level": 2},
            {"type": "paragraph", "text": "Use o menu Entidades para gerenciar categorias, produtos, clientes e pedidos."},
            {"type": "navigator", "text": "Produtos", "entity": "produtos",
             "showCrud": True, "showPosition": True},
            {"type": "dashboard", "text": "Dashboard do estoque"},
        ],
        "entities": [
            {"name": "categorias", "label": "Categorias", "displayField": "nome", "fields": [
                _f("text", "Nome", required=True, unique=True),
                _f("textarea", "Descrição", rows=3, showInList=False)]},
            {"name": "produtos", "label": "Produtos", "displayField": "nome", "fields": [
                _f("text", "Nome", required=True),
                _f("text", "SKU", unique=True, width="half"),
                _f("money", "Preço", required=True, min=0, width="half"),
                _f("number", "Estoque", required=True, min=0, step="1", width="half"),
                {"type": "relation", "label": "Categoria", "name": "categoria_id",
                 "required": True, "relationEntity": "categorias", "onDelete": "restrict",
                 "width": "half", "showInList": True},
                {"type": "m2m", "label": "Tags", "name": "tags",
                 "relationEntity": "tags", "showInList": True},
                _f("checkbox", "Ativo")]},
            {"name": "tags", "label": "Tags", "displayField": "nome", "fields": [
                _f("text", "Nome", required=True, unique=True)]},
            {"name": "clientes", "label": "Clientes", "displayField": "nome", "fields": [
                _f("text", "Nome", required=True),
                _f("email", "E-mail", unique=True, width="half"),
                _f("tel", "Telefone", width="half"),
                _f("cpf", "CPF", unique=True, width="half"),
                _f("cep", "CEP", width="half", autocomplete="postal-code"),
                _f("date", "Nascimento", width="half")]},
            {"name": "pedidos", "label": "Pedidos", "displayField": "codigo", "fields": [
                _f("text", "Código", required=True, unique=True, width="half"),
                _f("date", "Data", required=True, width="half"),
                {"type": "relation", "label": "Cliente", "name": "cliente_id",
                 "required": True, "relationEntity": "clientes", "onDelete": "restrict",
                 "width": "half", "showInList": True},
                _f("select", "Status", required=True, width="half",
                   options="Novo\nPago\nEnviado\nCancelado")]},
            {"name": "pedido_itens", "label": "Itens do pedido", "displayField": "pedido_id",
             "uniqueTogether": ["pedido_id", "produto_id"], "fields": [
                {"type": "relation", "label": "Pedido", "name": "pedido_id",
                 "required": True, "relationEntity": "pedidos", "onDelete": "cascade",
                 "width": "half", "showInList": True},
                {"type": "relation", "label": "Produto", "name": "produto_id",
                 "required": True, "relationEntity": "produtos", "onDelete": "restrict",
                 "width": "half", "showInList": True},
                _f("number", "Quantidade", required=True, min=1, step="1", width="half"),
                {"type": "money", "label": "Preço unitário", "name": "preco_unitario",
                 "required": True, "min": 0, "width": "half", "showInList": True}]},
        ]},
}


@app.route("/api/presets")
def presets():
    return jsonify(PRESETS)


@app.route("/api/render", methods=["POST"])
def render_preview():
    """Renderiza o formulário gerado (Jinja em sandbox) para o preview ao vivo."""
    data = body()
    canonical, _warnings = validate_project(data)
    _, files = build_files(data)
    tpl = {k.split("/", 1)[1]: v for k, v in files.items() if k.startswith("templates/")}
    env = SandboxedEnvironment(loader=DictLoader(tpl), autoescape=True)
    env.globals.update(url_for=lambda *a, **k: "#",
                       get_flashed_messages=lambda **k: [],
                       csrf_token=lambda: "preview")
    navigators = {e["name"]: {"position": 1, "total": 1, "first_id": 1,
                              "prev_id": None, "next_id": None, "last_id": 1}
                  for e in canonical["entities"]}
    return env.get_template("index.html").render(
        form={}, errors={}, navigators=navigators,
        dashboard_counts={"records": 12, "submissions": 3, "today": 2})


# Inicializa também sob WSGI/Gunicorn e nos testes que importam o módulo.
init_db()

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    if host not in {"127.0.0.1", "localhost", "::1"} and not GENERATOR_TOKEN:
        raise SystemExit(
            "Defina GENERATOR_TOKEN antes de expor o gerador fora do computador local.")
    app.run(host=host, debug=os.environ.get("FLASK_DEBUG") == "1",
            port=int(os.environ.get("PORT", 5050)))
