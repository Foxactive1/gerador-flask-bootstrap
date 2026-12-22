# Análise do gerador v2 e melhorias aplicadas na v3

## Leitura geral

A v2 já era uma base boa: separação clara entre construtor, geração de código e app gerado; proteção contra injeção de código/SSTI; upload com nome único; preview em Jinja sandbox; exportação ZIP completa. Os problemas principais não estavam na ideia, e sim em **segurança do app gerado**, **validação/canonicalização do projeto** e **ergonomia do construtor**.

## Achados críticos/altos corrigidos

1. **Envios públicos no app gerado** — `/submissions`, `/submissions.csv` e exclusão não tinham autenticação. Qualquer visitante poderia ler dados pessoais, exportar e apagar.
   - Correção: Basic Auth com `ADMIN_USER`/`ADMIN_PASSWORD`; sem senha, somente loopback; remoto sem senha recebe `503`.

2. **Senha em texto puro** — o preset de cadastro salvava a senha no JSON do SQLite e ela aparecia na listagem/CSV.
   - Correção: hash com Werkzeug, máscara na interface/CSV e aviso no construtor.

3. **Sem CSRF** — formulário e exclusão aceitavam POST sem token.
   - Correção: token por sessão nos dois fluxos.

4. **Validação server-side parcial** — e-mail/número/data dependiam quase só do navegador; sem limites de tamanho/intervalo.
   - Correção: validação por tipo, escolhas, `min/max`, `minLength/maxLength`, telefone e URL; erros por campo acessíveis.

5. **Projeto aceito sem canonicalização** — componentes desconhecidos, strings enormes, opções duplicadas, ID arbitrário e imagem `javascript:` podiam atravessar o backend.
   - Correção: `validate_project()` com whitelist, limites, nomes únicos, URL segura e avisos.

## Achados médios corrigidos

- `init_db()` só no `__main__`: sob WSGI/Gunicorn, gerador e app gerado podiam subir sem tabela.
- Excluir projeto inexistente retornava sucesso; erros 404/405/413 vinham em HTML.
- SQLite sem WAL/`busy_timeout`.
- Upload confiava só na extensão e podia deixar arquivo órfão se o banco falhasse.
- Listagem de envios carregava tudo e filtrava no navegador.
- CSV injection com espaços antes de `=`, `+`, `-` ou `@`.
- Slug do ZIP perdia letras acentuadas.
- ZIP sem `.gitignore`/`.env.example`; `requirements.txt` sem teto de versão.

## Interface: problemas corrigidos

- Não havia “Novo projeto”, excluir/duplicar salvo, estado salvo/não salvo nem desfazer/refazer.
- Reordenar dependia de drag-and-drop HTML5, ruim/inexistente no toque.
- Contador de nomes reiniciava ao recarregar e gerava nomes duplicados.
- JSON importado ou draft antigo com tipo desconhecido quebrava `drawList()`.
- Preview/código sem cancelamento: resposta antiga podia sobrescrever a nova.
- Sem busca na paleta, sem avisos de validação, sem larguras de preview, sem baixar arquivo individual.
- Tema do construtor não persistia; botões de ícone sem `aria-label`.

## O que foi preservado

- Arquitetura em dois arquivos (`gerador.py` + `builder.html`), fácil de rodar no Windows e no Termux.
- Proteções anti-SSTI/XSS e nomes de campo seguros da v2.
- Presets, preview ao vivo, código gerado legível e ZIP autocontido.

## Próximos degraus recomendados

1. **Entidades e CRUD relacional**: tabelas, relacionamentos, listagem/edição/exclusão geradas — é o salto de “gerador de formulário” para “gerador de sistema”.
2. **Usuários e papéis no app gerado**, substituindo Basic Auth quando houver produto multiusuário.
3. **Máscaras/validadores pt-BR**: CPF/CNPJ, CEP, moeda, telefone com DDD.
4. **Múltiplas páginas e navegação**, regras condicionais entre campos.
5. **Deploy assistido**: `render.yaml`/Dockerfile e checklist de variáveis.
6. **Testes dentro do ZIP gerado**, para o app nascer com smoke tests.


## V4 — entidades + CRUD relacional

Implementado a partir da v3: editor de entidades no construtor, schema canonicalizado com relacionamentos muitos-para-um, tabelas SQLite com FK/unique, CRUD administrativo completo no app gerado (lista/busca/ordenação/paginação/detalhe/edição/exclusão/CSV), preset Sistema de estoque e migração aditiva de colunas. Testes executam o CRUD gerado de verdade, incluindo restrict/cascade/set_null, unique, busca por relacionamento e migração com dados existentes.


## V5 — máscaras pt-BR

CPF, CNPJ (numérico e alfanumérico), CEP e moeda como tipos de primeira classe no formulário e nas entidades: máscara JS sem dependência, validação server-side com dígitos verificadores, armazenamento canônico (documentos sem pontuação, moeda em centavos inteiros), exibição formatada em listagens/detalhe/envios/CSV e busca por valor formatado. Presets Cadastro e Sistema de estoque atualizados para usar os novos tipos.


## V6 — Navegador estilo Delphi

Componente Navegador Delphi na paleta (entidade, posição/total, CRUD), barra de movimentação no detalhe/novo/editar/lista das entidades, Gravar/Cancelar com confirmação de descarte, atalhos Alt+Home/←/→/End e barras mestre-detalhe dos filhos relacionados com lista filtrada e novo filho pré-vinculado. Desligável por entidade.


## V7 — Muitos-para-muitos assistido

Campo M2M com tabela de junção automática (checkboxes, FK cascade, par único, busca/exibição por rótulo) e assistente no construtor que cria entidade de junção com campos extras e uniqueTogether do par. Preset de estoque com Tags em Produtos e Itens do pedido.


## V8 — Dashboard com gráficos

/dashboard e /dashboard.json no app gerado: KPIs, série diária 7/14/30/90, registros por entidade, distribuições automáticas (lista/checkbox/relacionamento/M2M), totais numéricos/moeda, últimos registros e componente Dashboard na paleta. CSS puro, sem biblioteca externa, área administrativa fail-closed.


## V9 — Deploy assistido

ZIP gerado com Dockerfile/.dockerignore/render.yaml/Procfile/docker-compose, DATA_DIR para banco/uploads persistentes, /health, produção fail-closed sem SECRET_KEY, ProxyFix opt-in e Gunicorn 1 worker + 4 threads para SQLite. README gerado com Render/Docker/backup. Imagem Docker não foi construída neste ambiente (sem Docker); Gunicorn real foi exercitado localmente.


## V10 — Interface modular vanilla + UX

builder.html virou casca; CSS/JS extraídos para static/ (módulos clássicos core/render/events/project), Bootstrap 5.3.2 local/offline em static/vendor, duplicar selecionado (botão + Ctrl+D), painel sticky em telas largas, paleta de comandos Ctrl+K e autosave opcional com toggle persistido (só projeto já salvo, debounce, sem criar projeto). Sem React/build/Node, preservando Windows/Termux. Correção do uid() ausente no assistente M2M.
