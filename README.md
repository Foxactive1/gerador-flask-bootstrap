# Gerador visual Flask + Bootstrap — v10

Construtor visual de formulários e sistemas Flask + Bootstrap 5, com entidades relacionais e CRUD completo, projetos salvos em SQLite, preview ao vivo, visualização do código gerado e exportação em ZIP.

## Como rodar

### Windows (PowerShell)

```powershell
py -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
py gerador.py
```

### Linux/Termux

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python gerador.py
```

Abra <http://127.0.0.1:5050>.

## Configuração do gerador

| Variável | Uso |
|---|---|
| `HOST` | Padrão `127.0.0.1`. |
| `PORT` | Padrão `5050`. |
| `GENERATOR_DB` | Caminho alternativo do SQLite de projetos. |
| `GENERATOR_TOKEN` | Obrigatório para expor fora do computador local; protege `/api/*`, exceto `/api/health`. |
| `FLASK_DEBUG=1` | Apenas desenvolvimento local. |

Exemplo para rede local com token:

```powershell
$env:HOST="0.0.0.0"
$env:GENERATOR_TOKEN="troque-por-um-token-longo"
py gerador.py
```

A interface pede o token quando recebe `401` e o guarda somente na sessão do navegador.

## Interface modular + UX (v10)

Evolução vanilla, sem React e sem build/Node:

- `builder.html` virou casca; CSS em `static/builder.css` e JS em módulos
  clássicos servidos pelo Flask (`static/js/core.js`, `render.js`,
  `events.js`, `project.js`, nessa ordem).
- **Bootstrap 5.3.2 local** em `static/vendor/` — o construtor funciona
  offline (Windows/Termux/Docker), sem CDN.
- **Duplicar selecionado**: botão “⧉ Item” na barra superior e `Ctrl+D`
  (além do botão por item que já existia).
- **Painel fixo**: propriedades/preview/código com `position: sticky` em
  telas largas (≥992px).
- **Paleta de comandos `Ctrl+K`**: busca componentes/campos e ações
  (novo, salvar, ZIP, preview, código, duplicar, tema, modos), com
  navegação por setas/Enter/Esc.
- **Autosave opcional**: toggle persistido no navegador; só salva projeto
  já salvo no servidor, com debounce de 2,5s — nunca cria projeto sozinho
  e não limpa o histórico de desfazer.
- Correção: `uid()` usado pelo assistente muitos-para-muitos não existia.

## Deploy assistido Render/Docker (v9)

O ZIP exportado agora nasce pronto para subir, sem montar arquivos na mão:

- **`Dockerfile`** (Python 3.12 slim, usuário não-root, volume `/data`, `HEALTHCHECK` em `/health`) e **`.dockerignore`**.
- **`render.yaml`** (Blueprint): build/start prontos, `healthCheckPath: /health`, `SECRET_KEY` gerada pela plataforma, `ADMIN_PASSWORD` pedida na criação (`sync: false`, nunca no código), `COOKIE_SECURE=1`, `TRUST_PROXY=1` e disco persistente em `/var/data`. Atenção: disco no Render exige plano pago — sem disco, banco e uploads são efêmeros.
- **`Procfile`** e **`docker-compose.yml`** com volume nomeado e segredos obrigatórios por ambiente.
- **`DATA_DIR`**: banco SQLite e uploads moram na pasta configurada (disco/volume), não mais fixos ao lado do `app.py`.
- **`/health`** público com estado do banco, para Render/Docker monitorarem.
- **Produção fail-closed**: `APP_ENV=production` sem `SECRET_KEY` recusa subir; sem `ADMIN_PASSWORD` a área administrativa continua 503 e o log avisa.
- Gunicorn com **1 worker + 4 threads** (SQLite sem lock entre processos) em todos os comandos gerados.
- README do app gerado com passo a passo Render/Docker/Compose, variáveis e backup.

Nada é publicado automaticamente: o deploy continua sendo uma ação sua na plataforma.

## Dashboard com gráficos (v8)

O app gerado ganha **`/dashboard`** (área administrativa, mesmo fail-closed dos Envios/Entidades) e **`/dashboard.json`**, sem biblioteca de gráficos externa — barras em CSS puro, responsivas e com tema claro/escuro:

- **KPIs**: registros, envios, criados hoje, no período e entidades.
- **Série temporal**: registros criados por dia (entidades + envios), período 7/14/30/90 dias, datas em horário de Brasília aproximado (UTC−3).
- **Registros por entidade** com barra proporcional, último registro e link para a lista.
- **Distribuições automáticas** (até 6 gráficos): campos de lista/opções, checkbox, relacionamento e muitos-para-muitos, com contagem e percentual — ex.: “Produtos por Status”, “Produtos por Tags”.
- **Totais numéricos/moeda** (até 8): soma, média, mínimo e máximo formatados em pt-BR/R$.
- **Últimos registros** de todas as entidades com link para o detalhe.
- **Componente “Dashboard” na paleta** do formulário: cartão com contadores ao vivo e botão para abrir o dashboard.
- Estado vazio amigável quando ainda não há dados.

## Muitos-para-muitos assistido (v7)

Dois caminhos, conforme a necessidade:

1. **Vínculo simples — campo “Muitos-para-muitos”** na entidade (ex.: Produtos × Tags). No formulário vira lista de checkboxes com rolagem; a tabela de junção (`produtos_tags`, com `source_id`/`target_id`, FK cascade e par único) é criada automaticamente. Não vira coluna na entidade. Obrigatório exige ao menos um item; ids inexistentes são recusados no servidor. Listagem, detalhe e CSV mostram os rótulos ligados, a busca encontra pelo rótulo relacionado e excluir um lado remove só os vínculos.
2. **Junção com campos extras — assistente** em Entidades → “Assistente muitos-para-muitos”: escolha entidade A e B, nome/rótulo da junção e campos extras (quantidade, preço unitário, observação). Ele cria a entidade de junção (ex.: `pedido_itens`) com os dois relacionamentos em cascade, **par único** (o mesmo produto não entra duas vezes no mesmo pedido) e CRUD completo — inclusive barra mestre-detalhe no pai e Novo filho pré-vinculado.

Preset Sistema de estoque atualizado: Produtos ganhou Tags (M2M simples), Pedidos virou cabeçalho e os produtos do pedido ficam em Itens do pedido com quantidade e preço unitário.

## Navegador estilo Delphi / DBNavigator (v6)

Sim — a barra da imagem virou componente e comportamento do CRUD gerado:

- **Componente “Navegador Delphi”** na paleta do formulário: escolha a entidade, título, mostrar posição/total e botões de CRUD. Na página inicial ele mostra `posição / total` e liga para primeiro registro, novo, editar e lista.
- **Detalhe da entidade**: barra completa `|◀ ◀ posição/total ▶ ▶|` + Novo, Editar, Excluir, Atualizar e Lista. Botões desabilitam nas pontas.
- **Novo/Editar**: mesma barra de movimentação, estado Inserindo/Editando e botões **✓ Gravar** (Post) e **✕ Cancelar**, com confirmação ao sair com alterações não gravadas.
- **Lista**: navegador de páginas com total de registros, Novo e Atualizar.
- **Mestre-detalhe** (o caso empresas/funcionários da imagem): no detalhe do pai aparecem barras dos filhos relacionados, com contagem, primeiro/último filho, Novo filho já vinculado e Lista filtrada pelo pai.
- **Atalhos**: `Alt+Home` primeiro, `Alt+←` anterior, `Alt+→` próximo, `Alt+End` último.
- Pode desligar por entidade em Entidades → “Barra de navegação estilo Delphi”.
- Diferença honesta para o Delphi desktop: aqui cada movimento é uma requisição HTTP (sem dataset em memória); gravar/cancelar valem para o formulário da página, não há transação pendente entre registros.

## Máscaras pt-BR (v5)

Novos tipos de campo, no formulário e nas entidades: **CPF**, **CNPJ**, **CEP** e **Moeda (R$)**.

- Máscara automática ao digitar/colar no navegador, sem biblioteca externa.
- Validação no servidor: dígitos verificadores de CPF e CNPJ, CEP com 8 dígitos e moeda pt-BR.
- CNPJ aceita o formato numérico e o novo formato alfanumérico (12 caracteres alfanuméricos + 2 dígitos verificadores).
- Armazenamento canônico: CPF/CNPJ/CEP sem pontuação e moeda em **centavos inteiros** (sem float). Isso faz `unique`, busca e ordenação funcionarem mesmo digitando com ou sem máscara.
- Listagens, detalhe, envios e CSV exibem formatado: `529.982.247-25`, `14400-000`, `R$ 1.234,56`.
- Moeda aceita `R$ 1.234,56`, `1234,56`, `1.234` (milhar) e `1234.56`; limites mínimo/máximo são em reais no construtor.
- Busca de entidade encontra CPF/CEP com máscara e moeda pelo valor formatado.
- Sem consulta externa de CEP: o campo valida formato, mas não busca endereço em API.

## Entidades + CRUD relacional (v4)

No construtor, alterne para **Entidades + CRUD** para criar entidades e campos. Cada entidade vira uma tabela SQLite no aplicativo gerado, com:

- `id`, `created_at` e `updated_at` automáticos;
- campos texto, e-mail, telefone, URL, número, data, textarea, select, radio, checkbox, arquivo, senha (hash) e relacionamento;
- relacionamento muitos-para-um com chave estrangeira real e `ON DELETE` configurável: `restrict`, `cascade` ou `set_null`;
- `unique` por campo, campo de exibição para selects/listagens e escolha do que aparece na listagem;
- CRUD completo em `/entities`: índice com contagens, lista com busca/ordenação/paginação, detalhe, novo, editar, excluir e CSV;
- mesma proteção administrativa dos envios (`ADMIN_PASSWORD` fora de localhost) e CSRF em todas as escritas;
- migração aditiva: regenerar com campo novo adiciona a coluna sem apagar dados. Renomear/remover campo não migra dados automaticamente.

O modelo pronto **Sistema de estoque** já vem com Categorias, Produtos, Clientes e Pedidos relacionados.

## O que a v3/v4 melhora

### Backend do gerador

- Projeto validado e canonicalizado no servidor (`POST /api/validate`), com avisos para a interface.
- Componentes desconhecidos removidos; textos, opções e colunas limitados; nomes únicos e seguros, inclusive com acentos.
- URL de imagem restrita a `http(s)` ou caminho relativo seguro.
- CRUD com duplicação, exclusão com `404` real, contagem de componentes e datas de criação/atualização.
- SQLite com WAL e `busy_timeout`; banco inicializado também sob WSGI/Gunicorn.
- Erros da API em JSON, headers de segurança, `Cache-Control: no-store` na API e health check.
- Token opcional para uso fora de localhost; exposição sem token é recusada na inicialização.

### Aplicativo gerado

- CSRF no formulário e na exclusão de envios.
- `/submissions`, CSV e exclusão protegidos: sem `ADMIN_PASSWORD`, só funcionam no próprio computador; em servidor, exigem autenticação Basic com `ADMIN_USER`/`ADMIN_PASSWORD`.
- Senha persistida somente como hash e mascarada na listagem/CSV.
- Validação server-side de e-mail, telefone, URL, número, data, escolhas, tamanho mínimo/máximo e limites.
- Erros por campo com `aria-invalid`, `aria-describedby` e repopulação sem devolver a senha.
- Novos campos Telefone e URL; autocomplete e limites configuráveis no construtor.
- Upload com extensão, assinatura binária dos formatos principais, nome único e limpeza se salvar falhar.
- Envios com busca e paginação no servidor; CSV protegido contra fórmula, inclusive após espaços.
- Headers de segurança, cookie `HttpOnly`/`SameSite=Lax`, `.gitignore` e `.env.example` no ZIP.
- Banco inicializado na importação, funcionando com `python app.py` e Gunicorn.

### Interface do construtor

- Novo projeto, duplicar/excluir projeto salvo e indicador de alterações não salvas.
- Desfazer/refazer, atalhos (`Ctrl+S`, `Ctrl+Z`, `Ctrl+Y`, `Ctrl+D`), mover com botões ou `Alt+↑/↓` — funciona sem depender de arrastar no celular.
- Busca na paleta, contagem de componentes e painel de avisos de validação.
- Importação/draft saneados: componente desconhecido não quebra mais a tela.
- Preview em largura desktop/tablet/celular, iframe em sandbox e cancelamento de requisições antigas.
- Código com metadados, copiar e baixar arquivo individual.
- Tema claro/escuro do construtor persistido e melhorias de acessibilidade/foco.

## Testes

```bash
pip install pytest
python -m pytest -q
```

Os testes executam também um aplicativo gerado de verdade: CSRF, validação, hash de senha, área administrativa, upload, CSV, XSS/SSTI e CRUD do gerador.

## Limites atuais / próximos degraus

- Relacionamentos são **muitos-para-um**. Muitos-para-muitos ainda exige entidade intermediária manual (ex.: `pedido_itens` apontando para pedido e produto).
- A área administrativa gerada usa Basic Auth; para produto multiusuário, o próximo passo é login com usuários/papéis.
- Migrations do app gerado são apenas aditivas (coluna nova); renomear/remover campo e mudar tipo/FK exigem migração manual. Não há deploy automático.
- Evoluções naturais: muitos-para-muitos assistido, múltiplas páginas, regras condicionais, templates de deploy e testes gerados junto do ZIP.

## Subir o gerador (Docker/Render)

### Docker

```bash
docker build -t innovaideia/gerador-flask-bootstrap:latest .
docker run --rm -p 5050:5050 -v gerador-data:/data \
  -e GENERATOR_TOKEN="troque-por-um-token-longo" \
  innovaideia/gerador-flask-bootstrap:latest
```

Abra http://localhost:5050 — a interface pede o `GENERATOR_TOKEN` na primeira chamada de API.

Com Docker Build Cloud (builder da conta):

```bash
docker buildx build --builder innovaideia \
  -t innovaideia/gerador-flask-bootstrap:latest --push .
```

### Render

Crie um Blueprint apontando para este repositório (`render.yaml` pronto), defina
`GENERATOR_TOKEN` quando pedido e confira `GET /api/health`. O disco em
`/var/data` guarda os projetos salvos e exige plano pago; sem disco, eles
somem a cada deploy/restart.

### Publicação automática (GitHub Actions → Docker Hub)

O workflow `.github/workflows/docker-publish.yml` roda os testes e publica
`innovaideia/gerador-flask-bootstrap` (`latest` na `main`, versão em tags
`vX.Y.Z` e `sha-<commit>`) a cada push. Configure uma única vez em
**Settings → Secrets and variables → Actions** do repositório:

- `DOCKERHUB_USERNAME` = `innovaideia`
- `DOCKERHUB_TOKEN` = Personal Access Token do Docker Hub (leitura/escrita)
