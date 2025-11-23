# RSL Manager

Aplicacao Streamlit para organizar referencias academicas a partir de arquivos RIS, relacionar os PDFs baixados e gerar visoes rapidas sobre a producao encontrada em revisoes sistematicas da literatura (RSL) focadas em visao computacional e explicabilidade (XAI).

## Contexto e motivacao
- Facilitar o monitoramento de artigos coletados em bases como IEEE, ACM e ScienceDirect.
- Centralizar, em uma unica interface web, o trabalho de triagem, anotacao e leitura de artigos de uma RSL.
- Padronizar a coleta de metadados relevantes para estudos sobre habilidades praticas, tecnicas de visao computacional e metodos de XAI.
- Permitir que pesquisadores relacionem rapidamente registros bibliograficos com PDFs ja armazenados localmente.

## Principais funcionalidades
- Gerenciamento de multiplas RSLs independentes, cada uma com titulo, descricao, colunas dinamicas e estado persistente.
- Upload de arquivos `.ris` e conversao automatica das entradas em uma tabela editavel.
- Inferencia automatica da fonte (IEEE, ACM, ScienceDirect ou desconhecida) e construcao de candidatos a links de download.
- Colunas dinamicas configuraveis para registrar criterios especificos da RSL (metodologia, tecnica de XAI, contexto educacional etc.).
- Sugestoes de preenchimento por autocomplete com listas editaveis.
- Vinculo automatico de PDFs existentes no diretorio configurado, com indicacao de disponibilidade para leitura.
- Dashboard interativo com graficos Altair (linha temporal, ranking de palavras-chave e distribuicoes por coluna dinamica).
- Persistencia de estado em `app_state.json`, mantendo multiplas RSLs com artigos, configuracoes e contagem de palavras-chave entre sessoes.
- Normalizacao dos titulos dos artigos para evitar caracteres invalidos em nomes de arquivo no Windows (`,`, `/`, `:` etc.).

## Requisitos
- Python 3.10 ou superior recomendado.
- Sistemas operacionais testados: Windows 10/11.
- Dependencias listadas em `requirements.txt`:
  - Streamlit
  - pandas
  - rispy
  - Altair

## Instalacao e execucao
```bash
python -m venv .venv
source .venv/Scripts/activate  # em Windows Git Bash
pip install -r requirements.txt
streamlit run streamlit_app.py
```

> Caso utilize PowerShell, ative o ambiente com `.venv\Scripts\Activate.ps1`.

## Como usar
1. Acesse `http://localhost:8501` apos iniciar o Streamlit.
2. Na barra lateral, selecione uma RSL existente ou crie uma nova informando titulo e descricao.
3. Configure o diretorio onde os PDFs estao armazenados (padrao `downloads/`).
4. Ajuste os nomes das colunas dinamicas e as listas de sugestoes conforme os criterios da RSL selecionada.
5. Faça o upload de um arquivo `.ris` e clique em **Processar arquivo** para popular a tabela de artigos.
6. Utilize a tabela para revisar metadados, marcar registros para exclusao ou abrir artigos disponiveis.
7. Clique em **Vincular PDFs existentes** para localizar automaticamente arquivos que correspondem aos titulos dos artigos.
8. Acesse a aba **Dashboard** para analisar evolucao anual e temas recorrentes da colecao.

## Persistencia de dados
- `app_state.json` guarda todas as RSLs, incluindo artigos, colunas dinamicas, opcoes de autocomplete, contagem de palavras-chave e metadados (titulo/descricao).
- O arquivo e atualizado a cada acao relevante; mantenha-o versionado para compartilhar o progresso das RSLs.
- PDFs vinculados permanecem no diretorio configurado e nao sao copiados ou movidos pela aplicacao.

## Estrutura de pastas
- `streamlit_app.py`: codigo principal da interface Streamlit.
- `requirements.txt`: lista de dependencias.
- `app_state.json`: estado persistido da ultima sessao.
- `downloads/`: pasta padrao para localizar PDFs (criada automaticamente se nao existir).
- `static/linked_pdfs/`: espaco reservado para assets estaticos gerenciados manualmente.

## Boas praticas e dicas
- Limpe nomes de arquivos PDF para facilitar o vinculo automatico (o aplicativo sanitiza os titulos importados, mas garantir correspondencia ajuda).
- Atualize periodicamente as listas de autocomplete para refletir taxonomias da pesquisa.
- Utilize o filtro de exclusao na tabela antes de apagar registros para evitar perdas acidentais.
- Mantenha um repositorio Git para acompanhar iteracoes da RSL e compartilhar o `app_state.json` com a equipe.

## Proximos passos sugeridos
- Exportar a planilha consolidada em CSV/Excel diretamente pela interface.
- Integrar com APIs das bases para baixar PDFs automaticamente quando permitido.
- Adicionar autenticacao leve para cenarios colaborativos.
- Criar testes automatizados para as funcoes de parsing e persistencia.
