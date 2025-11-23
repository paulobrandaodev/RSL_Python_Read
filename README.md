# RSL Manager

Aplicacao Streamlit para organizar referencias academic as partir de arquivos RIS, relacionar os PDFs baixados e gerar visoes rapidas sobre a producao encontrada em uma revisao sistematica da literatura (RSL) focada em visao computacional e explicabilidade (XAI).

## Contexto e motivacao
- Facilitar o monitoramento de artigos coletados em bases como IEEE, ACM e ScienceDirect.
- Centralizar, em uma unica interface web, o trabalho de triagem, anotacao e leitura de artigos de uma RSL.
- Padronizar a coleta de metadados relevantes para estudos sobre habilidades praticas, tecnicas de visao computacional e metodos de XAI.
- Permitir que pesquisadores relacionem rapidamente registros bibliograficos com PDFs ja armazenados localmente.

## Principais funcionalidades
- Upload de arquivos `.ris` e conversao automatica das entradas em uma tabela editavel.
- Inferencia automatica da fonte (IEEE, ACM, ScienceDirect ou desconhecida) e construcao de candidatos a links de download.
- Colunas dinamicas configuraveis para registrar criterios especificos da RSL (metodologia, tecnica de XAI, contexto educacional etc.).
- Sugestoes de preenchimento por autocomplete com listas editaveis.
- Vinculo automatico de PDFs existentes no diretorio configurado, com indicacao de disponibilidade para leitura.
- Dashboard interativo com graficos Altair (linha temporal, ranking de palavras-chave e distribuicoes por coluna dinamica).
- Persistencia de estado em `app_state.json`, mantendo artigos, configuracoes e contagem de palavras-chave entre sessoes.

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
2. Configure na barra lateral o diretorio onde os PDFs estao armazenados (padrao `downloads/`).
3. Ajuste os nomes das colunas dinamicas e suas listas de sugestoes conforme os criterios da sua RSL.
4. Faça o upload de um arquivo `.ris` e clique em **Processar arquivo** para popular a tabela.
5. Utilize a tabela para revisar metadados, marcar registros para exclusao ou abrir artigos disponiveis.
6. Clique em **Vincular PDFs existentes** para localizar automaticamente arquivos que correspondem aos titulos dos artigos.
7. Acesse a aba **Dashboard** para analisar evolucao anual e temas recorrentes da colecao.

## Persistencia de dados
- `app_state.json` guarda artigos, colunas dinamicas, opcoes de autocomplete e contagem de palavras-chave.
- O arquivo e atualizado a cada acao relevante; mantenha-o versionado para compartilhar o progresso da RSL.
- PDFs vinculados permanecem no diretorio configurado e nao sao copiados ou movidos pela aplicacao.

## Estrutura de pastas
- `streamlit_app.py`: codigo principal da interface Streamlit.
- `requirements.txt`: lista de dependencias.
- `app_state.json`: estado persistido da ultima sessao.
- `downloads/`: pasta padrao para localizar PDFs (criada automaticamente se nao existir).
- `static/linked_pdfs/`: espaco reservado para assets estaticos gerenciados manualmente.

## Boas praticas e dicas
- Limpe nomes de arquivos PDF para facilitar o vinculo automatico (titulo semelhante ao registrado no RIS).
- Atualize periodicamente as listas de autocomplete para refletir taxonomias da pesquisa.
- Utilize o filtro de exclusao na tabela antes de apagar registros para evitar perdas acidentais.
- Mantenha um repositorio Git para acompanhar iteracoes da RSL e compartilhar o `app_state.json` com a equipe.

## Proximos passos sugeridos
- Exportar a planilha consolidada em CSV/Excel diretamente pela interface.
- Integrar com APIs das bases para baixar PDFs automaticamente quando permitido.
- Adicionar autenticacao leve para cenarios colaborativos.
- Criar testes automatizados para as funcoes de parsing e persistencia.
