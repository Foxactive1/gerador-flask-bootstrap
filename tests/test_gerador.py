import base64
import importlib.util
import io
import json
import os
import re
import sqlite3
import subprocess
import sys
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("GENERATOR_DB", str(ROOT / "test-generator.db"))
sys.path.insert(0, str(ROOT))

import gerador  # noqa: E402


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(gerador, "DB", str(tmp_path / "generator.db"))
    monkeypatch.setattr(gerador, "GENERATOR_TOKEN", "")
    gerador.init_db()
    gerador.app.config.update(TESTING=True)
    return gerador.app.test_client()


def project(**overrides):
    data = {
        "name": "Cadastro Ação",
        "theme": "primary",
        "sqlite": True,
        "components": [
            {"type": "text", "label": "Nome", "name": "nome", "required": True,
             "minLength": 3, "maxLength": 80, "autocomplete": "name"},
            {"type": "email", "label": "E-mail", "name": "email", "required": True},
            {"type": "tel", "label": "Telefone", "name": "telefone"},
            {"type": "url", "label": "Site", "name": "site"},
            {"type": "number", "label": "Idade", "name": "idade", "min": 0, "max": 120},
            {"type": "password", "label": "Senha", "name": "senha", "required": True,
             "minLength": 8},
            {"type": "hidden", "name": "origem", "value": "builder"},
            {"type": "button", "text": "Cadastrar", "btnType": "submit"},
        ],
    }
    data.update(overrides)
    return data


def load_generated(tmp_path, monkeypatch, data=None, admin_password=None):
    title, files = gerador.build_files(data or project())
    for relative, content in files.items():
        path = tmp_path / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    if admin_password is None:
        monkeypatch.delenv("ADMIN_PASSWORD", raising=False)
    else:
        monkeypatch.setenv("ADMIN_PASSWORD", admin_password)
    monkeypatch.setenv("SECRET_KEY", "test-secret")
    module_name = "generated_app_" + re.sub(r"\W", "_", str(tmp_path))
    spec = importlib.util.spec_from_file_location(module_name, tmp_path / "app.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    module.app.config.update(TESTING=True)
    return module, files


def csrf(client):
    html = client.get("/").get_data(as_text=True)
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match
    return match.group(1)


def valid_payload(token):
    return {
        "_csrf": token,
        "nome": "Dione Castro",
        "email": "dione@example.com",
        "telefone": "(16) 99999-9999",
        "site": "https://example.com",
        "idade": "46",
        "senha": "senha-super-secreta",
        "origem": "valor-adulterado",
    }


def test_health_validate_and_canonical_warnings(client):
    assert client.get("/api/health").json == {"ok": True, "version": "10.0.0"}
    response = client.post("/api/validate", json={
        "name": "Teste",
        "components": [
            {"type": "email", "label": "E-mail", "name": "E-mail"},
            {"type": "email", "label": "Outro", "name": "e_mail"},
            {"type": "image", "src": "javascript:alert(1)"},
            {"type": "desconhecido"},
            {"type": "select", "label": "Cidade", "options": "Franca\nFranca\n"},
        ],
    })
    assert response.status_code == 200
    data = response.json
    assert [c.get("name") for c in data["project"]["components"][:2]] == ["e_mail", "e_mail_2"]
    assert data["project"]["components"][2]["src"] == ""
    assert data["project"]["components"][3]["options"] == "Franca"
    assert any("desconhecido" in warning for warning in data["warnings"])
    assert any("imagem" in warning for warning in data["warnings"])


def test_project_crud_duplicate_and_real_404(client):
    created = client.post("/api/projects", json=project())
    assert created.status_code == 200
    pid = created.json["id"]
    assert created.json["project"]["schemaVersion"] == 10

    listing = client.get("/api/projects").json
    assert listing[0]["component_count"] == len(project()["components"])
    assert listing[0]["created_at"]

    duplicated = client.post(f"/api/projects/{pid}/duplicate")
    assert duplicated.status_code == 201
    assert duplicated.json["project"]["name"].endswith("(cópia)")

    assert client.delete("/api/projects/nao-existe-123").status_code == 404
    assert client.delete(f"/api/projects/{pid}").status_code == 200
    assert client.get(f"/api/projects/{pid}").status_code == 404


def test_generator_token_when_configured(client, monkeypatch):
    monkeypatch.setattr(gerador, "GENERATOR_TOKEN", "segredo")
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/projects").status_code == 401
    assert client.get("/api/projects", headers={"X-Generator-Token": "segredo"}).status_code == 200


def test_export_zip_has_safe_slug_and_support_files(client):
    response = client.post("/api/export", json=project())
    assert response.status_code == 200
    assert "cadastro-acao.zip" in response.headers["Content-Disposition"]
    with zipfile.ZipFile(io.BytesIO(response.data)) as archive:
        names = set(archive.namelist())
    assert {".gitignore", ".env.example", "app.py", "templates/index.html"} <= names


def test_generated_app_csrf_validation_hash_and_hidden(tmp_path, monkeypatch):
    module, files = load_generated(tmp_path, monkeypatch)
    compile(files["app.py"], "app.py", "exec")
    client = module.app.test_client()

    assert client.post("/", data=valid_payload("errado")).status_code == 400

    token = csrf(client)
    invalid = valid_payload(token)
    invalid.update({"nome": "Di", "email": "invalido", "idade": "999"})
    response = client.post("/", data=invalid)
    assert response.status_code == 400
    html = response.get_data(as_text=True)
    assert "pelo menos 3 caracteres" in html
    assert "e-mail válido" in html
    assert "no máximo 120" in html
    assert "senha-super-secreta" not in html

    response = client.post("/", data=valid_payload(token))
    assert response.status_code == 302
    with sqlite3.connect(tmp_path / "app.db") as con:
        saved = json.loads(con.execute("SELECT data FROM submissions").fetchone()[0])
    assert saved["idade"] == 46
    assert saved["origem"] == "builder"
    assert saved["senha"] != "senha-super-secreta"
    assert saved["senha"].startswith(("scrypt:", "pbkdf2:"))

    submissions = client.get("/submissions").get_data(as_text=True)
    assert "••••••" in submissions
    assert saved["senha"] not in submissions
    csv_text = client.get("/submissions.csv").get_data(as_text=True)
    assert "[protegido]" in csv_text
    assert saved["senha"] not in csv_text


def test_generated_admin_fails_closed_remotely_and_accepts_basic_auth(tmp_path, monkeypatch):
    module, _ = load_generated(tmp_path, monkeypatch)
    remote = module.app.test_client()
    response = remote.get("/submissions", environ_base={"REMOTE_ADDR": "203.0.113.10"})
    assert response.status_code == 503
    assert b"ADMIN_PASSWORD" in response.data

    protected, _ = load_generated(tmp_path / "protected", monkeypatch, admin_password="admin-secret")
    client = protected.app.test_client()
    assert client.get("/submissions").status_code == 401
    credentials = base64.b64encode(b"admin:admin-secret").decode()
    assert client.get("/submissions", headers={"Authorization": f"Basic {credentials}"}).status_code == 200


def test_generated_upload_signature_and_csv_formula(tmp_path, monkeypatch):
    data = project(components=[
        {"type": "text", "label": "Observação", "name": "obs"},
        {"type": "file", "label": "Foto", "name": "foto", "required": True},
        {"type": "button", "text": "Enviar", "btnType": "submit"},
    ])
    module, _ = load_generated(tmp_path, monkeypatch, data)
    client = module.app.test_client()
    token = csrf(client)

    fake = client.post("/", data={
        "_csrf": token, "obs": "x",
        "foto": (io.BytesIO(b"not a png"), "foto.png"),
    }, content_type="multipart/form-data")
    assert fake.status_code == 400
    assert "Arquivo inválido" in fake.get_data(as_text=True)

    real_png = b"\x89PNG\r\n\x1a\n" + b"restante"
    ok = client.post("/", data={
        "_csrf": token, "obs": "  =2+2",
        "foto": (io.BytesIO(real_png), "foto.png"),
    }, content_type="multipart/form-data")
    assert ok.status_code == 302
    assert "'=2+2" in client.get("/submissions.csv").get_data(as_text=True)


def test_ssti_and_xss_are_neutralized_in_preview(client):
    payload = project(components=[
        {"type": "heading", "text": "{{ 7*7 }} <script>alert(1)</script>"},
        {"type": "select", "label": "Opção", "name": "opcao",
         "options": "{{ config }}\n<script>"},
        {"type": "button", "text": "Enviar", "btnType": "submit"},
    ])
    response = client.post("/api/render", json=payload)
    assert response.status_code == 200
    html = response.get_data(as_text=True)
    assert "49" not in html
    assert "<script>alert(1)</script>" not in html
    assert "&#123;&#123;" in html


def relational_project():
    return {
        "name": "Loja",
        "components": [{"type": "heading", "text": "Loja", "level": 2}],
        "entities": [
            {"name": "categorias", "label": "Categorias", "displayField": "nome", "fields": [
                {"type": "text", "label": "Nome", "name": "nome", "required": True, "unique": True},
            ]},
            {"name": "produtos", "label": "Produtos", "displayField": "nome", "fields": [
                {"type": "text", "label": "Nome", "name": "nome", "required": True},
                {"type": "text", "label": "SKU", "name": "sku", "unique": True},
                {"type": "number", "label": "Preço", "name": "preco", "min": 0, "step": "0.01"},
                {"type": "relation", "label": "Categoria", "name": "categoria_id",
                 "required": True, "relationEntity": "categorias", "onDelete": "restrict"},
                {"type": "checkbox", "label": "Ativo", "name": "ativo"},
            ]},
            {"name": "anexos", "label": "Anexos", "displayField": "titulo", "fields": [
                {"type": "text", "label": "Título", "name": "titulo", "required": True},
                {"type": "relation", "label": "Produto", "name": "produto_id",
                 "relationEntity": "produtos", "onDelete": "cascade"},
            ]},
            {"name": "observacoes", "label": "Observações", "displayField": "texto", "fields": [
                {"type": "text", "label": "Texto", "name": "texto", "required": True},
                {"type": "relation", "label": "Produto", "name": "produto_id",
                 "relationEntity": "produtos", "onDelete": "set_null"},
            ]},
        ],
    }


def entity_csrf(client, path):
    html = client.get(path).get_data(as_text=True)
    match = re.search(r'name="_csrf" value="([^"]+)"', html)
    assert match, html
    return match.group(1)


def test_validate_entities_canonicalizes_and_warns(client):
    response = client.post("/api/validate", json={
        "name": "Teste",
        "components": [],
        "entities": [
            {"name": "id", "label": "Clientes", "fields": [
                {"type": "text", "label": "Nome", "name": "id", "required": True},
                {"type": "relation", "label": "Pai", "name": "pai_id", "required": True,
                 "relationEntity": "inexistente", "onDelete": "set_null"},
            ]},
            {"name": "id", "label": "Duplicada", "fields": []},
        ],
    })
    assert response.status_code == 200
    entities = response.json["project"]["entities"]
    assert entities[0]["name"] == "id_entidade"
    assert entities[0]["fields"][0]["name"] == "id_campo"
    assert entities[0]["fields"][1]["relationEntity"] == ""
    assert entities[0]["fields"][1]["onDelete"] == "restrict"
    assert entities[1]["name"] == "id_entidade_2"
    assert any("inexistente" in w for w in response.json["warnings"])


def test_generated_relational_crud_end_to_end(tmp_path, monkeypatch):
    module, files = load_generated(tmp_path, monkeypatch, relational_project())
    assert "templates/entity_list.html" in files
    client = module.app.test_client()

    # Área de entidades é administrativa: remoto sem ADMIN_PASSWORD falha fechado.
    assert client.get("/entities", environ_base={"REMOTE_ADDR": "203.0.113.10"}).status_code == 503
    assert "Categorias" in client.get("/entities").get_data(as_text=True)

    token = entity_csrf(client, "/entities/categorias/new")
    created = client.post("/entities/categorias/new", data={"_csrf": token, "nome": "Bebidas"})
    assert created.status_code == 302
    assert "/entities/categorias/1" in created.headers["Location"]

    duplicate = client.post("/entities/categorias/new", data={"_csrf": token, "nome": "Bebidas"})
    assert duplicate.status_code == 409
    assert "Já existe" in duplicate.get_data(as_text=True)

    token = entity_csrf(client, "/entities/produtos/new")
    invalid = client.post("/entities/produtos/new", data={
        "_csrf": token, "nome": "Suco", "sku": "S1", "preco": "-1", "categoria_id": "999"})
    assert invalid.status_code == 400
    assert "pelo menos 0" in invalid.get_data(as_text=True)
    assert "não encontrado" in invalid.get_data(as_text=True)

    created = client.post("/entities/produtos/new", data={
        "_csrf": token, "nome": "Suco de laranja", "sku": "S1", "preco": "12.50",
        "categoria_id": "1", "ativo": "on"})
    assert created.status_code == 302

    listing = client.get("/entities/produtos?q=Bebidas&sort=nome&dir=asc").get_data(as_text=True)
    assert "Suco de laranja" in listing and "Bebidas" in listing
    assert "Suco de laranja" in client.get("/entities/produtos.csv").get_data(as_text=True)

    # Restrict: categoria com produto não pode ser excluída.
    token = entity_csrf(client, "/entities/categorias/1")
    blocked = client.post("/entities/categorias/1/delete", data={"_csrf": token})
    assert blocked.status_code == 302
    assert client.get("/entities/categorias/1").status_code == 200

    # Cascade e set_null.
    token = entity_csrf(client, "/entities/anexos/new")
    assert client.post("/entities/anexos/new", data={
        "_csrf": token, "titulo": "Foto", "produto_id": "1"}).status_code == 302
    token = entity_csrf(client, "/entities/observacoes/new")
    assert client.post("/entities/observacoes/new", data={
        "_csrf": token, "texto": "Revisar", "produto_id": "1"}).status_code == 302

    token = entity_csrf(client, "/entities/produtos/1/edit")
    edited = client.post("/entities/produtos/1/edit", data={
        "_csrf": token, "nome": "Suco integral", "sku": "S1", "preco": "13",
        "categoria_id": "1"})
    assert edited.status_code == 302
    assert "Suco integral" in client.get("/entities/produtos/1").get_data(as_text=True)

    token = entity_csrf(client, "/entities/produtos/1")
    assert client.post("/entities/produtos/1/delete", data={"_csrf": token}).status_code == 302
    with sqlite3.connect(tmp_path / "app.db") as con:
        con.execute("PRAGMA foreign_keys=ON")
        assert con.execute("SELECT COUNT(*) FROM anexos").fetchone()[0] == 0
        assert con.execute("SELECT produto_id FROM observacoes").fetchone()[0] is None
        fk = con.execute("PRAGMA foreign_key_list(produtos)").fetchall()
    assert fk and fk[0][2] == "categorias" and fk[0][6] == "RESTRICT"


def test_generated_entity_additive_migration(tmp_path, monkeypatch):
    module, _ = load_generated(tmp_path, monkeypatch, relational_project())
    client = module.app.test_client()
    token = entity_csrf(client, "/entities/categorias/new")
    client.post("/entities/categorias/new", data={"_csrf": token, "nome": "Mercearia"})

    evolved = relational_project()
    evolved["entities"][0]["fields"].append(
        {"type": "text", "label": "Cor", "name": "cor"})
    module2, _ = load_generated(tmp_path, monkeypatch, evolved)
    with sqlite3.connect(tmp_path / "app.db") as con:
        columns = {row[1] for row in con.execute("PRAGMA table_info(categorias)")}
        assert "cor" in columns
        assert con.execute("SELECT nome FROM categorias").fetchone()[0] == "Mercearia"
    assert module2.app.test_client().get("/entities/categorias").status_code == 200


def test_stock_preset_has_related_entities(client):
    presets = client.get("/api/presets").json
    assert "sistema_estoque" in presets
    canonical, warnings = gerador.validate_project(presets["sistema_estoque"])
    assert warnings == []
    assert [e["name"] for e in canonical["entities"]] == [
        "categorias", "produtos", "tags", "clientes", "pedidos", "pedido_itens"]


def mask_project():
    return {
        "name": "Cadastro BR",
        "components": [
            {"type": "cpf", "label": "CPF", "name": "cpf", "required": True},
            {"type": "cnpj", "label": "CNPJ", "name": "cnpj"},
            {"type": "cep", "label": "CEP", "name": "cep", "required": True},
            {"type": "money", "label": "Valor", "name": "valor", "required": True, "min": 0},
            {"type": "button", "text": "Enviar", "btnType": "submit"},
        ],
        "entities": [
            {"name": "clientes", "label": "Clientes", "displayField": "nome", "fields": [
                {"type": "text", "label": "Nome", "name": "nome", "required": True},
                {"type": "cpf", "label": "CPF", "name": "cpf", "required": True, "unique": True},
                {"type": "cep", "label": "CEP", "name": "cep"},
                {"type": "money", "label": "Saldo", "name": "saldo", "min": 0},
            ]},
        ],
    }


def test_mask_helpers_money_parsing(tmp_path, monkeypatch):
    module, _ = load_generated(tmp_path, monkeypatch, mask_project())
    assert module._parse_money_cents("R$ 1.234,56") == 123456
    assert module._parse_money_cents("1234,5") == 123450
    assert module._parse_money_cents("1.234") == 123400
    assert module._parse_money_cents("1234.56") == 123456
    assert module._parse_money_cents("-R$ 10,00") == -1000
    assert module._parse_money_cents("1,234") is None
    assert module._parse_money_cents("abc") is None
    assert module.format_money(123456) == "R$ 1.234,56"
    assert module.format_money(-1000) == "-R$ 10,00"
    assert module._valid_cpf("529.982.247-25")
    assert not module._valid_cpf("111.111.111-11")
    assert module._valid_cnpj("11.222.333/0001-81")
    assert module._valid_cnpj("AB.C12.345/6789-23")  # alfanumérico
    assert not module._valid_cnpj("11.222.333/0001-82")


def test_generated_form_masks_canonical_storage_and_display(tmp_path, monkeypatch):
    module, files = load_generated(tmp_path, monkeypatch, mask_project())
    assert 'data-mask="cpf"' in files["templates/index.html"]
    assert "formatMask" in files["templates/base.html"]
    client = module.app.test_client()
    token = csrf(client)

    invalid = client.post("/", data={
        "_csrf": token, "cpf": "111.111.111-11", "cnpj": "11.222.333/0001-82",
        "cep": "1234", "valor": "-1,00"})
    assert invalid.status_code == 400
    html = invalid.get_data(as_text=True)
    assert "CPF válido" in html and "CNPJ válido" in html
    assert "CEP válido" in html and "pelo menos R$ 0,00" in html

    ok = client.post("/", data={
        "_csrf": token, "cpf": "529.982.247-25", "cnpj": "ab.c12.345/6789-23",
        "cep": "14400-000", "valor": "R$ 1.234,56"})
    assert ok.status_code == 302
    with sqlite3.connect(tmp_path / "app.db") as con:
        saved = json.loads(con.execute("SELECT data FROM submissions").fetchone()[0])
    assert saved == {"cpf": "52998224725", "cnpj": "ABC12345678923",
                     "cep": "14400000", "valor": 123456}
    submissions = client.get("/submissions").get_data(as_text=True)
    assert "529.982.247-25" in submissions
    assert "AB.C12.345/6789-23" in submissions
    assert "14400-000" in submissions
    assert "R$ 1.234,56" in submissions
    assert "R$ 1.234,56" in client.get("/submissions.csv").get_data(as_text=True)


def test_generated_entity_masks_unique_search_and_csv(tmp_path, monkeypatch):
    module, files = load_generated(tmp_path, monkeypatch, mask_project())
    assert 'data-mask="{{ field.type }}"' in files["templates/entity_form.html"]
    client = module.app.test_client()
    token = entity_csrf(client, "/entities/clientes/new")
    created = client.post("/entities/clientes/new", data={
        "_csrf": token, "nome": "Dione", "cpf": "529.982.247-25",
        "cep": "14400-000", "saldo": "R$ 2.500,00"})
    assert created.status_code == 302

    # Mesmo CPF sem máscara colide no unique porque o armazenamento é canônico.
    duplicate = client.post("/entities/clientes/new", data={
        "_csrf": token, "nome": "Outro", "cpf": "52998224725",
        "cep": "", "saldo": "10,00"})
    assert duplicate.status_code == 409

    with sqlite3.connect(tmp_path / "app.db") as con:
        row = con.execute("SELECT cpf, cep, saldo FROM clientes").fetchone()
        types = {r[1]: r[2] for r in con.execute("PRAGMA table_info(clientes)")}
    assert row == ("52998224725", "14400000", 250000)
    assert types["saldo"] == "INTEGER"  # centavos, sem float

    detail = client.get("/entities/clientes/1").get_data(as_text=True)
    assert "529.982.247-25" in detail and "14400-000" in detail
    assert "R$ 2.500,00" in detail
    assert "Dione" in client.get(
        "/entities/clientes", query_string={"q": "529.982.247-25"}).get_data(as_text=True)
    assert "Dione" in client.get(
        "/entities/clientes", query_string={"q": "R$ 2.500,00"}).get_data(as_text=True)
    assert "R$ 2.500,00" in client.get("/entities/clientes.csv").get_data(as_text=True)


def test_presets_use_masks(client):
    presets = client.get("/api/presets").json
    cadastro_types = [c["type"] for c in presets["cadastro"]["components"]]
    assert "cpf" in cadastro_types and "cep" in cadastro_types
    estoque = presets["sistema_estoque"]["entities"]
    produtos = next(e for e in estoque if e["name"] == "produtos")
    assert next(f for f in produtos["fields"] if f["name"] == "preco")["type"] == "money"
    clientes = next(e for e in estoque if e["name"] == "clientes")
    assert {"cpf", "cep"} <= {f["type"] for f in clientes["fields"]}


def navigator_project(show=True):
    data = relational_project()
    data["components"] = [
        {"type": "heading", "text": "Loja", "level": 2},
        {"type": "navigator", "text": "Produtos", "entity": "produtos",
         "showCrud": True, "showPosition": True},
    ]
    for entity in data["entities"]:
        entity["showNavigator"] = show
    return data


def seed_products(client):
    token = entity_csrf(client, "/entities/categorias/new")
    client.post("/entities/categorias/new", data={"_csrf": token, "nome": "Bebidas"})
    token = entity_csrf(client, "/entities/produtos/new")
    for i in range(1, 5):
        response = client.post("/entities/produtos/new", data={
            "_csrf": token, "nome": f"Produto {i}", "sku": f"S{i}",
            "preco": "10", "categoria_id": "1", "ativo": "on"})
        assert response.status_code == 302


def test_navigator_component_validation_and_preview(client):
    bad = client.post("/api/validate", json={
        "name": "X", "components": [{"type": "navigator", "entity": "nada"}],
        "entities": []})
    assert bad.json["project"]["components"][0]["entity"] == ""
    assert any("Navegador Delphi" in w for w in bad.json["warnings"])

    preview = client.post("/api/render", json=navigator_project())
    assert preview.status_code == 200
    html = preview.get_data(as_text=True)
    assert "1 / 1" in html and "＋ Novo" in html and "|◀" in html


def test_generated_dbnavigator_movement_and_crud(tmp_path, monkeypatch):
    module, files = load_generated(tmp_path, monkeypatch, navigator_project())
    assert "data-nav" in files["templates/entity_detail.html"]
    assert "Alt+Home" in files["templates/entity_detail.html"]
    assert "data-confirm-dirty" in files["templates/base.html"]
    client = module.app.test_client()
    seed_products(client)

    home = client.get("/").get_data(as_text=True)
    assert "1 / 4" in home and "Produtos" in home

    detail = client.get("/entities/produtos/3").get_data(as_text=True)
    assert "3 / 4" in detail
    assert "/entities/produtos/1" in detail  # primeiro
    assert "/entities/produtos/2" in detail  # anterior
    assert "/entities/produtos/4" in detail  # próximo/último
    assert "＋ Novo" in detail and "✎ Editar" in detail and "🗑 Excluir" in detail

    first = client.get("/entities/produtos/1").get_data(as_text=True)
    assert 'data-nav="prev" title="Anterior (Alt+←)" aria-label="Anterior" href="#"' in first or "disabled" in first
    last = client.get("/entities/produtos/4").get_data(as_text=True)
    assert "4 / 4" in last

    edit = client.get("/entities/produtos/2/edit").get_data(as_text=True)
    assert "2 / 4" in edit and "✓ Gravar" in edit and "✕ Cancelar" in edit
    assert "Editando" in edit

    listing = client.get("/entities/produtos").get_data(as_text=True)
    assert "1 / 1 · 4 registro(s)" in listing


def test_generated_master_detail_child_navigator(tmp_path, monkeypatch):
    module, _ = load_generated(tmp_path, monkeypatch, navigator_project())
    client = module.app.test_client()
    seed_products(client)

    category = client.get("/entities/categorias/1").get_data(as_text=True)
    assert "Produtos relacionados" in category
    assert "filter_field=categoria_id" in category
    assert "categoria_id=1" in category  # novo filho pré-preenchido

    filtered = client.get(
        "/entities/produtos",
        query_string={"filter_field": "categoria_id", "filter_value": "1"}
    ).get_data(as_text=True)
    assert "Filtro:" in filtered and "Produto 1" in filtered

    new_child = client.get(
        "/entities/produtos/new", query_string={"categoria_id": "1"}
    ).get_data(as_text=True)
    assert 'value="1" selected' in new_child

    invalid_filter = client.get(
        "/entities/produtos",
        query_string={"filter_field": "nome", "filter_value": "1"}
    ).get_data(as_text=True)
    assert "Filtro:" not in invalid_filter


def test_navigator_can_be_hidden_per_entity(tmp_path, monkeypatch):
    module, _ = load_generated(tmp_path, monkeypatch, navigator_project(show=False))
    client = module.app.test_client()
    seed_products(client)
    detail = client.get("/entities/produtos/1").get_data(as_text=True)
    assert "Navegador Produtos" not in detail
    assert "Produto 1" in detail


def m2m_project():
    return {
        "name": "Loja M2M", "components": [],
        "entities": [
            {"name": "tags", "label": "Tags", "displayField": "nome", "fields": [
                {"type": "text", "label": "Nome", "name": "nome", "required": True, "unique": True}]},
            {"name": "produtos", "label": "Produtos", "displayField": "nome", "fields": [
                {"type": "text", "label": "Nome", "name": "nome", "required": True},
                {"type": "m2m", "label": "Tags", "name": "tags", "required": True,
                 "relationEntity": "tags", "showInList": True}]},
            {"name": "pedidos", "label": "Pedidos", "displayField": "codigo", "fields": [
                {"type": "text", "label": "Código", "name": "codigo", "required": True, "unique": True}]},
            {"name": "pedido_itens", "label": "Itens do pedido", "displayField": "pedido_id",
             "uniqueTogether": ["pedido_id", "produto_id"], "fields": [
                {"type": "relation", "label": "Pedido", "name": "pedido_id", "required": True,
                 "relationEntity": "pedidos", "onDelete": "cascade"},
                {"type": "relation", "label": "Produto", "name": "produto_id", "required": True,
                 "relationEntity": "produtos", "onDelete": "restrict"},
                {"type": "number", "label": "Quantidade", "name": "quantidade",
                 "required": True, "min": 1, "step": "1"},
                {"type": "money", "label": "Preço unitário", "name": "preco_unitario",
                 "required": True, "min": 0}]},
        ],
    }


def test_generated_m2m_field_junction_crud(tmp_path, monkeypatch):
    module, files = load_generated(tmp_path, monkeypatch, m2m_project())
    assert "produtos_tags" in files["app.py"]
    client = module.app.test_client()
    token = entity_csrf(client, "/entities/tags/new")
    for nome in ("Promo", "Novo", "Premium"):
        assert client.post("/entities/tags/new", data={
            "_csrf": token, "nome": nome}).status_code == 302

    token = entity_csrf(client, "/entities/produtos/new")
    form = client.get("/entities/produtos/new").get_data(as_text=True)
    assert 'type="checkbox"' in form and "Promo" in form
    assert "tabela de junção é criada automaticamente" in form

    missing = client.post("/entities/produtos/new", data={"_csrf": token, "nome": "Sem tag"})
    assert missing.status_code == 400
    invalid = client.post("/entities/produtos/new", data={
        "_csrf": token, "nome": "Inválido", "tags": ["999"]})
    assert invalid.status_code == 400

    created = client.post("/entities/produtos/new", data={
        "_csrf": token, "nome": "Camiseta", "tags": ["1", "2", "2"]})
    assert created.status_code == 302
    with sqlite3.connect(tmp_path / "app.db") as con:
        links = con.execute(
            "SELECT source_id, target_id FROM produtos_tags ORDER BY target_id").fetchall()
        columns = [r[1] for r in con.execute("PRAGMA table_info(produtos)")]
    assert links == [(1, 1), (1, 2)]
    assert "tags" not in columns  # M2M não vira coluna

    detail = client.get("/entities/produtos/1").get_data(as_text=True)
    assert "Novo, Promo" in detail
    assert "Camiseta" in client.get(
        "/entities/produtos", query_string={"q": "Promo"}).get_data(as_text=True)
    assert "Novo, Promo" in client.get("/entities/produtos.csv").get_data(as_text=True)

    token = entity_csrf(client, "/entities/produtos/1/edit")
    edited = client.post("/entities/produtos/1/edit", data={
        "_csrf": token, "nome": "Camiseta", "tags": ["3"]})
    assert edited.status_code == 302
    with sqlite3.connect(tmp_path / "app.db") as con:
        assert con.execute("SELECT target_id FROM produtos_tags").fetchall() == [(3,)]

    # Excluir a tag remove só o vínculo (cascade na junção).
    token = entity_csrf(client, "/entities/tags/3/edit")
    assert client.post("/entities/tags/3/delete", data={"_csrf": token}).status_code == 302
    with sqlite3.connect(tmp_path / "app.db") as con:
        assert con.execute("SELECT COUNT(*) FROM produtos_tags").fetchone()[0] == 0
        assert con.execute("SELECT COUNT(*) FROM produtos").fetchone()[0] == 1


def test_generated_junction_entity_unique_pair(tmp_path, monkeypatch):
    module, _ = load_generated(tmp_path, monkeypatch, m2m_project())
    client = module.app.test_client()
    token = entity_csrf(client, "/entities/tags/new")
    client.post("/entities/tags/new", data={"_csrf": token, "nome": "Promo"})
    token = entity_csrf(client, "/entities/produtos/new")
    client.post("/entities/produtos/new", data={
        "_csrf": token, "nome": "Camiseta", "tags": ["1"]})
    token = entity_csrf(client, "/entities/pedidos/new")
    client.post("/entities/pedidos/new", data={"_csrf": token, "codigo": "P1"})

    token = entity_csrf(client, "/entities/pedido_itens/new")
    item = {"_csrf": token, "pedido_id": "1", "produto_id": "1",
            "quantidade": "2", "preco_unitario": "R$ 49,90"}
    assert client.post("/entities/pedido_itens/new", data=item).status_code == 302
    duplicate = client.post("/entities/pedido_itens/new", data=item)
    assert duplicate.status_code == 409
    assert "combinação de Pedido, Produto" in duplicate.get_data(as_text=True)

    order = client.get("/entities/pedidos/1").get_data(as_text=True)
    assert "Itens do pedido relacionados" in order


def test_preset_estoque_has_m2m_and_junction(client):
    estoque = client.get("/api/presets").json["sistema_estoque"]["entities"]
    names = [e["name"] for e in estoque]
    assert "tags" in names and "pedido_itens" in names
    produtos = next(e for e in estoque if e["name"] == "produtos")
    assert next(f for f in produtos["fields"] if f["name"] == "tags")["type"] == "m2m"
    itens = next(e for e in estoque if e["name"] == "pedido_itens")
    assert itens["uniqueTogether"] == ["pedido_id", "produto_id"]


def dashboard_project():
    data = m2m_project()
    data["components"] = [{"type": "dashboard", "text": "Dashboard da loja"}]
    # Campo categórico e numérico para distribuição/totais.
    data["entities"][1]["fields"] += [
        {"type": "select", "label": "Status", "name": "status",
         "options": "Ativo\nPausado", "showInList": True},
        {"type": "money", "label": "Preço", "name": "preco", "min": 0, "showInList": True},
        {"type": "checkbox", "label": "Destaque", "name": "destaque", "showInList": True},
    ]
    return data


def test_generated_dashboard_charts_and_json(tmp_path, monkeypatch):
    module, files = load_generated(tmp_path, monkeypatch, dashboard_project())
    assert "templates/dashboard.html" in files
    assert "dash-series" in files["templates/dashboard.html"]
    client = module.app.test_client()

    home = client.get("/").get_data(as_text=True)
    assert "Dashboard da loja" in home and "Abrir dashboard" in home

    empty = client.get("/dashboard")
    assert empty.status_code == 200
    assert "Ainda não há dados" in empty.get_data(as_text=True)

    token = entity_csrf(client, "/entities/tags/new")
    client.post("/entities/tags/new", data={"_csrf": token, "nome": "Promo"})
    client.post("/entities/tags/new", data={"_csrf": token, "nome": "Novo"})
    token = entity_csrf(client, "/entities/produtos/new")
    assert client.post("/entities/produtos/new", data={
        "_csrf": token, "nome": "Camiseta", "tags": ["1", "2"],
        "status": "Ativo", "preco": "R$ 100,00", "destaque": "on"}).status_code == 302
    assert client.post("/entities/produtos/new", data={
        "_csrf": token, "nome": "Calça", "tags": ["1"],
        "status": "Pausado", "preco": "R$ 200,00"}).status_code == 302

    page = client.get("/dashboard", query_string={"days": "7"})
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    assert "Registros criados por dia" in html
    assert "Registros por entidade" in html
    assert "Produtos por Status" in html
    assert "Produtos por Tags" in html
    assert "Promo" in html and "R$ 300,00" in html  # total de preços
    assert "Camiseta" in html and "Últimos registros" in html

    data = client.get("/dashboard.json", query_string={"days": "7"}).json
    assert data["days"] == 7
    assert data["kpis"]["records"] == 4  # 2 tags + 2 produtos
    assert data["kpis"]["today"] == 4
    assert len(data["series"]) == 7
    assert sum(point["count"] for point in data["series"]) == 4
    produtos = next(c for c in data["entity_cards"] if c["entity"]["name"] == "produtos")
    assert produtos["count"] == 2 and produtos["percent"] == 100
    assert any(d["title"] == "Produtos por Status" for d in data["distributions"])
    assert any(n["total"] == "R$ 300,00" for n in data["numeric"])

    invalid_days = client.get("/dashboard.json", query_string={"days": "999"}).json
    assert invalid_days["days"] == 14


def test_dashboard_requires_admin_remotely(tmp_path, monkeypatch):
    module, _ = load_generated(tmp_path, monkeypatch, dashboard_project())
    client = module.app.test_client()
    response = client.get(
        "/dashboard", environ_base={"REMOTE_ADDR": "203.0.113.10"})
    assert response.status_code == 503


def test_generated_deploy_files(tmp_path, monkeypatch):
    module, files = load_generated(tmp_path, monkeypatch, dashboard_project())
    for name in ("Dockerfile", ".dockerignore", "render.yaml", "Procfile",
                 "docker-compose.yml"):
        assert name in files
    assert "--workers 1 --threads 4" in files["Dockerfile"]
    assert "DATA_DIR=/data" in files["Dockerfile"]
    assert "HEALTHCHECK" in files["Dockerfile"] and "/health" in files["Dockerfile"]
    assert "healthCheckPath: /health" in files["render.yaml"]
    assert "generateValue: true" in files["render.yaml"]
    assert "mountPath: /var/data" in files["render.yaml"]
    assert "sync: false" in files["render.yaml"]
    assert files["Procfile"].startswith("web: gunicorn --workers 1")
    assert "app-data:/data" in files["docker-compose.yml"]
    assert "DATA_DIR=" in files[".env.example"]
    assert "## Deploy" in files["README.md"]
    assert "sem disco" in files["README.md"].lower()

    client = module.app.test_client()
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json["ok"] is True and health.json["database"] == "ok"


def write_generated(tmp_path, project):
    _title, files = gerador.build_files(project)
    for path, content in files.items():
        target = tmp_path / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    return files


def test_generated_data_dir_and_production_secret(tmp_path):
    write_generated(tmp_path, dashboard_project())
    data_dir = tmp_path / "persistente"
    env = {**os.environ, "DATA_DIR": str(data_dir), "APP_ENV": "production",
           "SECRET_KEY": "segredo-de-teste", "ADMIN_PASSWORD": "senha-de-teste"}
    result = subprocess.run(
        [sys.executable, "-c",
         "import app; c=app.app.test_client(); print(c.get('/health').json); "
         "print(app.DB_PATH); print(app.UPLOAD_DIR)"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stderr
    assert "'database': 'ok'" in result.stdout
    assert str(data_dir / "app.db") in result.stdout
    assert (data_dir / "app.db").exists()

    env.pop("SECRET_KEY")
    refused = subprocess.run(
        [sys.executable, "-c", "import app"],
        cwd=tmp_path, env=env, capture_output=True, text=True, timeout=30)
    assert refused.returncode != 0
    assert "SECRET_KEY é obrigatória em produção" in refused.stderr


def test_builder_shell_and_static_assets(client):
    page = client.get("/")
    assert page.status_code == 200
    html = page.get_data(as_text=True)
    for ref in ("/static/vendor/bootstrap.min.css", "/static/builder.css",
                "/static/vendor/bootstrap.bundle.min.js", "/static/js/core.js",
                "/static/js/render.js", "/static/js/events.js",
                "/static/js/project.js"):
        assert ref in html
    assert "cdn.jsdelivr.net" not in html
    assert 'id="commandPalette"' in html and 'id="autosave"' in html
    assert 'id="duplicateSelected"' in html
    for path in ("static/builder.css", "static/vendor/bootstrap.min.css",
                 "static/vendor/bootstrap.bundle.min.js", "static/js/core.js",
                 "static/js/render.js", "static/js/events.js",
                 "static/js/project.js"):
        response = client.get("/" + path)
        assert response.status_code == 200, path
        assert len(response.data) > 100, path
    project_js = client.get("/static/js/project.js").get_data(as_text=True)
    assert "scheduleAutosave" in project_js and "openCommandPalette" in project_js
    assert "if (!autosaveEnabled() || !P.id) return" in project_js
