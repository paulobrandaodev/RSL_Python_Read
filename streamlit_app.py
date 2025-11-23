"""Streamlit app para baixar artigos a partir de arquivos RIS."""
from __future__ import annotations

import difflib
import io
import json
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple, cast

import altair as alt
import pandas as pd
import rispy
import streamlit as st
import base64

st.set_page_config(page_title="RSL Manager", layout="wide")

DEFAULT_OUTPUT_DIR = Path("downloads")
DEFAULT_DYNAMIC_COLUMNS: List[str] = [
    "Tipo de estudo",
    "Tipo de habilidade prática analisada",
    "Técnica de visão computacional utilizada",
    "Método de explicabilidade empregado",
    "Métricas de avaliação",
    "Principais resultados",
    "Limitações relatadas",
    "Contexto educacional",
]

DEFAULT_AUTOCOMPLETE_OPTIONS: Dict[str, List[str]] = {
    "Tipo de estudo": [
        "Estudo de caso",
        "Revisão sistemática",
        "Experimento controlado",
        "Quase-experimento",
        "Survey",
    ],
    "Tipo de habilidade prática analisada": [
        "Programação",
        "Robótica",
        "Visão computacional",
        "Manipulação de dados",
    ],
    "Técnica de visão computacional utilizada": [
        "CNN",
        "Transfer Learning",
        "Detecção de objetos",
        "Segmentação",
    ],
    "Método de explicabilidade empregado": [
        "LIME",
        "Grad-CAM",
        "SHAP",
        "Perturbação",
    ],
    "Métricas de avaliação": [
        "Acurácia",
        "Precisão",
        "Revocação",
        "F1-Score",
        "AUC",
    ],
    "Principais resultados": [
        "Melhora significativa",
        "Resultados mistos",
        "Sem melhoria",
    ],
    "Limitações relatadas": [
        "Amostra pequena",
        "Generalização limitada",
        "Dependência de hardware",
    ],
    "Contexto educacional": [
        "Ensino médio",
        "Graduação",
        "Pós-graduação",
        "Formação corporativa",
    ],
}

STATE_FILE = Path(__file__).parent / "app_state.json"

# Dataclass para organizar dados do artigo usados em múltiplas etapas.
@dataclass
class ArticleRecord:
    record_id: int
    title: str
    year: str
    source: str
    authors: str
    online_link: str
    download_candidates: List[str]
    local_path: Optional[Path]
    keywords: List[str]
    doi: Optional[str]
    extra: Dict[str, str]
    status: str = "Pendente"
    error: Optional[str] = None


def sanitize_filename(raw_title: str) -> str:
    """Garante nomes de arquivo seguros."""
    fallback = "artigo"
    base = raw_title.strip() if raw_title else fallback
    slug = re.sub(r"[^A-Za-z0-9\-_. ]", "", base)
    slug = re.sub(r"\s+", " ", slug).strip()
    slug = slug.replace(" ", "_")
    return slug or fallback


def ensure_list(value: Optional[Iterable[str]]) -> List[str]:
    if not value:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


def normalize_cell(value: object) -> str:
    if isinstance(value, str):
        return value
    if value is None:
        return ""
    try:
        if pd.isna(cast(Any, value)):
            return ""
    except Exception:
        pass
    try:
        if value != value:  # NaN check
            return ""
    except Exception:
        pass
    return str(value)


def normalize_str_list(value: object) -> List[str]:
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [str(item) for item in value if item is not None]
    return [str(value)]


def coalesce_string(values: Sequence[Optional[Iterable[str] | str]]) -> str:
    for candidate in values:
        if not candidate:
            continue
        if isinstance(candidate, list):
            filtered = [val for val in candidate if val]
            if filtered:
                return str(filtered[0])
        elif isinstance(candidate, tuple):
            filtered = [val for val in candidate if val]
            if filtered:
                return str(filtered[0])
        else:
            return str(candidate)
    return ""


def infer_source(urls: List[str], record: Dict[str, object]) -> str:
    database_field = record.get("database")
    if isinstance(database_field, (list, tuple, set)):
        database_tokens = [str(item) for item in database_field if item]
    elif database_field:
        database_tokens = [str(database_field)]
    else:
        database_tokens = []
    candidates = " ".join(urls + database_tokens)
    lowered = candidates.lower()
    if "ieeexplore" in lowered or "ieee" in lowered:
        return "IEEE"
    if "dl.acm.org" in lowered or "acm" in lowered:
        return "ACM"
    if "sciencedirect" in lowered or "elsevier" in lowered:
        return "ScienceDirect"
    publisher = str(record.get("publisher")) if record.get("publisher") else ""
    if publisher:
        lowered_pub = publisher.lower()
        if "ieee" in lowered_pub:
            return "IEEE"
        if "acm" in lowered_pub:
            return "ACM"
        if "elsevier" in lowered_pub or "sciencedirect" in lowered_pub:
            return "ScienceDirect"
    return "Desconhecida"


def extract_ieee_arnumber(urls: List[str]) -> Optional[str]:
    pattern = re.compile(r"(?:document|iel)/([0-9]{5,})")
    for url in urls:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return None


def extract_sciencedirect_pii(urls: List[str]) -> Optional[str]:
    pattern = re.compile(r"/pii/([A-Z0-9]+)")
    for url in urls:
        match = re.search(pattern, url)
        if match:
            return match.group(1)
    return None


def build_download_candidates(
    source: str,
    urls: List[str],
    doi: Optional[str],
    record: Dict[str, object],
) -> List[str]:
    candidates: List[str] = []
    for url in urls:
        if url not in candidates:
            candidates.append(url)
    if doi:
        doi_url = f"https://doi.org/{doi}"
        if doi_url not in candidates:
            candidates.append(doi_url)
    if source == "IEEE":
        arnumber = extract_ieee_arnumber(urls) or record.get("id") or record.get("accession_number")
        if arnumber:
            arnumber_str = str(arnumber)
            ieee_urls = [
                f"https://ieeexplore.ieee.org/stamp/stamp.jsp?tp=&arnumber={arnumber_str}",
                f"https://ieeexplore.ieee.org/ielx7/{arnumber_str}.pdf",
            ]
            for url in ieee_urls:
                if url not in candidates:
                    candidates.append(url)
    if source == "ACM" and doi:
        acm_pdf = f"https://dl.acm.org/doi/pdf/{doi}"
        if acm_pdf not in candidates:
            candidates.append(acm_pdf)
    if source == "ScienceDirect":
        pii = extract_sciencedirect_pii(urls) or record.get("pii")
        if pii:
            pii_str = str(pii)
            sd_urls = [
                f"https://www.sciencedirect.com/science/article/pii/{pii_str}/pdf",
                f"https://www.sciencedirect.com/science/article/pii/{pii_str}/pdfft?isDTMRedir=true",
            ]
            for url in sd_urls:
                if url not in candidates:
                    candidates.append(url)
    return candidates


def serialize_article(article: ArticleRecord) -> Dict[str, object]:
    return {
        "record_id": article.record_id,
        "title": article.title,
        "year": article.year,
        "source": article.source,
        "authors": article.authors,
        "online_link": article.online_link,
        "download_candidates": article.download_candidates,
        "local_path": str(article.local_path) if article.local_path else None,
        "keywords": article.keywords,
        "doi": article.doi,
        "extra": article.extra,
        "status": article.status,
        "error": article.error,
    }


def deserialize_article(payload: Dict[str, object]) -> ArticleRecord:
    local_path_value = payload.get("local_path")
    if isinstance(local_path_value, (str, Path)) and local_path_value:
        try:
            local_path = Path(local_path_value)
        except (TypeError, ValueError):
            local_path = None
    else:
        local_path = None
    record_id_value = payload.get("record_id")
    if isinstance(record_id_value, (int, float, str)):
        try:
            record_id = int(record_id_value)
        except (TypeError, ValueError):
            record_id = -1
    else:
        record_id = -1
    download_candidates = normalize_str_list(payload.get("download_candidates"))
    keywords = normalize_str_list(payload.get("keywords"))
    doi_value = payload.get("doi")
    doi = str(doi_value) if doi_value is not None and doi_value != "" else None
    extra_payload = payload.get("extra", {})
    extra: Dict[str, str] = {}
    if isinstance(extra_payload, dict):
        extra = {str(key): str(value) for key, value in extra_payload.items() if key is not None}
    status_value = payload.get("status")
    status = str(status_value) if status_value not in (None, "") else "Pendente"
    error_value = payload.get("error")
    error = str(error_value) if error_value not in (None, "") else None
    return ArticleRecord(
        record_id=record_id,
        title=str(payload.get("title", "")),
        year=str(payload.get("year", "")),
        source=str(payload.get("source", "")),
        authors=str(payload.get("authors", "")),
        online_link=str(payload.get("online_link", "")),
        download_candidates=download_candidates,
        local_path=local_path,
        keywords=keywords,
        doi=doi,
        extra=extra,
        status=status,
        error=error,
    )


def apply_dataframe_defaults(dataframe: pd.DataFrame, dynamic_columns: List[str]) -> pd.DataFrame:
    base_columns = [
        "Excluir",
        "Título",
        "Ano",
        "Fonte",
        "Autor(es)",
        "Link para o artigo online",
        "Ler artigo baixado",
    ]
    allowed_columns = set(base_columns + list(dynamic_columns))
    for column in base_columns:
        if column not in dataframe.columns:
            default_value: object
            if column == "Excluir":
                default_value = False
            elif column == "Ler artigo baixado":
                default_value = "Não localizado"
            else:
                default_value = ""
            dataframe[column] = default_value
    for column in dynamic_columns:
        if column not in dataframe.columns:
            dataframe[column] = ""
    extras = [column for column in dataframe.columns if column not in allowed_columns]
    if extras:
        dataframe = dataframe.drop(columns=extras)
    dataframe["Excluir"] = dataframe["Excluir"].fillna(False).astype(bool)
    return dataframe


def persist_state() -> None:
    if not st.session_state.get("state_loaded"):
        return
    data: Dict[str, object] = {
        "dynamic_columns": st.session_state.get("dynamic_columns", []),
        "autocomplete_options": st.session_state.get("autocomplete_options", {}),
        "articles": [serialize_article(article) for article in st.session_state.get("articles", [])],
        "dataframe": None,
        "keyword_counter": dict(st.session_state.get("keyword_counter", Counter())),
    }
    dataframe = st.session_state.get("articles_df")
    if dataframe is not None:
        safe_df = dataframe.fillna("").copy()
        safe_df.index = safe_df.index.astype(str)
        data["dataframe"] = safe_df.to_dict(orient="index")
    try:
        with STATE_FILE.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
    except Exception:
        pass


def load_persisted_state() -> None:
    if not STATE_FILE.exists():
        return
    try:
        with STATE_FILE.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception:
        return

    dynamic_columns = payload.get("dynamic_columns")
    if isinstance(dynamic_columns, list) and dynamic_columns:
        st.session_state.dynamic_columns = [str(column) for column in dynamic_columns]

    autocomplete_options = payload.get("autocomplete_options")
    if isinstance(autocomplete_options, dict):
        normalized_options: Dict[str, List[str]] = {}
        for key, values in autocomplete_options.items():
            if isinstance(values, list):
                normalized_options[str(key)] = [str(value) for value in values]
        if normalized_options:
            st.session_state.autocomplete_options.update(normalized_options)

    articles_payload = payload.get("articles", [])
    st.session_state.articles = [deserialize_article(record) for record in articles_payload]

    dataframe_payload = payload.get("dataframe")
    if isinstance(dataframe_payload, dict) and dataframe_payload:
        dataframe = pd.DataFrame.from_dict(dataframe_payload, orient="index")
        dataframe.index = dataframe.index.map(int)
        st.session_state.articles_df = apply_dataframe_defaults(dataframe, st.session_state.dynamic_columns)
    else:
        st.session_state.articles_df = None

    keyword_counter_payload = payload.get("keyword_counter", {})
    if isinstance(keyword_counter_payload, dict):
        st.session_state.keyword_counter = Counter({str(k): int(v) for k, v in keyword_counter_payload.items()})

    if st.session_state.articles and st.session_state.articles_df is None:
        rebuilt_df = build_dataframe(st.session_state.articles, st.session_state.dynamic_columns)
        st.session_state.articles_df = apply_dataframe_defaults(rebuilt_df, st.session_state.dynamic_columns)
        update_session_state_after_download(st.session_state.articles, st.session_state.articles_df)


def find_matching_pdf(article: ArticleRecord, output_dir: Path) -> Optional[Path]:
    sanitized = sanitize_filename(article.title).lower()
    if not sanitized:
        return None
    best_match: Optional[Path] = None
    best_score = 0.0
    for pdf_path in output_dir.glob("*.pdf"):
        stem = pdf_path.stem.lower()
        if sanitized in stem or stem in sanitized:
            return pdf_path.resolve()
        score = difflib.SequenceMatcher(None, sanitized, stem).ratio()
        if score > best_score:
            best_score = score
            best_match = pdf_path
    return best_match.resolve() if best_match and best_score >= 0.6 else None


def link_existing_pdfs(
    articles: List[ArticleRecord],
    dataframe: pd.DataFrame,
    output_dir: Path,
) -> None:
    for article in articles:
        match = find_matching_pdf(article, output_dir)
        if match:
            article.local_path = match
        else:
            article.local_path = None
    update_session_state_after_download(articles, dataframe)
def load_articles_from_ris(file_bytes: bytes) -> Tuple[List[ArticleRecord], Counter[str]]:
    """Converte o arquivo RIS em registros estruturados."""
    text_buffer = io.StringIO(file_bytes.decode("utf-8", errors="ignore"))
    entries = rispy.load(text_buffer)
    articles: List[ArticleRecord] = []
    keyword_counter: Counter[str] = Counter()
    for idx, entry in enumerate(entries):
        urls = ensure_list(entry.get("url")) + ensure_list(entry.get("link"))
        urls = [url.strip() for url in urls if url]
        title = coalesce_string((entry.get("title"), entry.get("primary_title")))
        year = coalesce_string((entry.get("year"), entry.get("publication_year"), entry.get("date")))
        authors = "; ".join(ensure_list(entry.get("authors")))
        source = infer_source(urls, entry)
        doi = coalesce_string((entry.get("doi"),)) or None
        keywords = ensure_list(entry.get("keywords")) + ensure_list(entry.get("kw"))
        keywords = [kw.strip() for kw in keywords if kw]
        keyword_counter.update(kw.lower() for kw in keywords)
        download_candidates = build_download_candidates(source, urls, doi, entry)
        article = ArticleRecord(
            record_id=idx,
            title=title or "Sem título",
            year=year,
            source=source,
            authors=authors,
            online_link=urls[0] if urls else (f"https://doi.org/{doi}" if doi else ""),
            download_candidates=download_candidates,
            local_path=None,
            keywords=keywords,
            doi=doi,
            extra={
                "ieee_arnumber": str(extract_ieee_arnumber(urls) or ""),
                "sciencedirect_pii": str(extract_sciencedirect_pii(urls) or ""),
            },
        )
        articles.append(article)
    return articles, keyword_counter


def build_dataframe(articles: List[ArticleRecord], dynamic_columns: List[str]) -> pd.DataFrame:
    base_data = []
    indices = []
    for article in articles:
        row = {
            "Excluir": False,
            "Título": article.title,
            "Ano": article.year,
            "Fonte": article.source,
            "Autor(es)": article.authors,
            "Link para o artigo online": article.online_link,
            "Ler artigo baixado": "Disponível" if article.local_path else "Não localizado",
        }
        for column in dynamic_columns:
            row.setdefault(column, "")
        base_data.append(row)
        indices.append(article.record_id)
    df = pd.DataFrame(base_data)
    df.index = pd.Index(indices, name="record_id")
    return df


def ensure_output_directory(path_str: str) -> Path:
    target = Path(path_str).expanduser().resolve()
    target.mkdir(parents=True, exist_ok=True)
    return target


def update_session_state_after_download(
    articles: List[ArticleRecord],
    dataframe: pd.DataFrame,
) -> None:
    for article in articles:
        if article.record_id not in dataframe.index:
            continue
        if article.local_path and article.local_path.exists():
            dataframe.at[article.record_id, "Ler artigo baixado"] = "Disponível"
        else:
            dataframe.at[article.record_id, "Ler artigo baixado"] = "Não localizado"
        dataframe.at[article.record_id, "Excluir"] = False


def render_dashboard(
    dataframe: pd.DataFrame,
    keyword_counter: Counter[str],
    dynamic_columns: List[str],
) -> None:
    st.subheader("Publicações ao longo do tempo")
    year_counts = dataframe["Ano"].value_counts().reset_index()
    year_counts.columns = ["Ano", "Quantidade"]
    if not year_counts.empty:
        chart = (
            alt.Chart(year_counts)
            .mark_line(point=True)
            .encode(x="Ano", y="Quantidade")
            .properties(height=300)
        )
        st.altair_chart(chart, use_container_width=True)
    else:
        st.info("Nenhum ano identificado nos registros carregados.")

    st.subheader("Top 15 palavras-chave")
    if keyword_counter:
        keywords_df = pd.DataFrame(keyword_counter.most_common(15), columns=["Palavra-chave", "Quantidade"])
        chart = (
            alt.Chart(keywords_df)
            .mark_bar()
            .encode(x="Quantidade", y=alt.Y("Palavra-chave", sort="-x"))
            .properties(height=400)
        )
        st.altair_chart(chart, use_container_width=True)
    else:
        st.info("Nenhuma palavra-chave encontrada no arquivo RIS.")

    st.subheader("Distribuição nas colunas dinâmicas")
    for column in dynamic_columns:
        if column not in dataframe.columns:
            continue
        value_counts = dataframe[column].replace("", "Não preenchido").value_counts().reset_index()
        value_counts.columns = [column, "Quantidade"]
        if value_counts.empty:
            continue
        chart = (
            alt.Chart(value_counts)
            .mark_bar()
            .encode(x="Quantidade", y=alt.Y(column, sort="-x"))
            .properties(height=300, title=column)
        )
        st.altair_chart(chart, use_container_width=True)


def text_column_with_autocomplete(label: str, options: List[str]):
    if options:
        preview = ", ".join(options[:5])
        suffix = "…" if len(options) > 5 else ""
        help_text = f"Sugestões (digite livremente): {preview}{suffix}"
    else:
        help_text = "Digite livremente."
    return st.column_config.TextColumn(label, help=help_text)


def rebuild_keyword_counter(articles: List[ArticleRecord]) -> Counter[str]:
    fresh_counter: Counter[str] = Counter()
    for article in articles:
        fresh_counter.update(kw.lower() for kw in article.keywords)
    return fresh_counter


def get_article_by_record_id(record_id: int) -> Optional[ArticleRecord]:
    for article in st.session_state.articles:
        if article.record_id == record_id:
            return article
    return None


def render_edit_modal(record_id: int) -> None:
    if st.session_state.articles_df is None:
        st.session_state.edit_modal_record_id = None
        return
    if record_id not in st.session_state.articles_df.index:
        st.session_state.edit_modal_record_id = None
        return
    article = get_article_by_record_id(record_id)
    if article is None:
        st.session_state.edit_modal_record_id = None
        return

    row = st.session_state.articles_df.loc[record_id]
    st.markdown(
        """
        <style>
        div[data-testid="stDialog"] > div:first-child > div:first-child {
            min-width: 1200px !important;
        }
        iframe {
            height: 1950px !important;
        }
        </style>
        """,
        unsafe_allow_html=True,
    )

    modal_title = f"Editar artigo: {normalize_cell(row.get('Título', 'Sem título')) or 'Sem título'}"
    @st.dialog(modal_title)
    def _show_modal() -> None:
        left_col, right_col = st.columns([1, 2])
        with left_col:
            with st.form(f"edit_form_{record_id}"):
                title_value = st.text_input(
                    "Título",
                    value=normalize_cell(row.get("Título", "")),
                    key=f"form_title_{record_id}",
                )
                year_value = st.text_input(
                    "Ano",
                    value=normalize_cell(row.get("Ano", "")),
                    key=f"form_year_{record_id}",
                )
                source_value = st.text_input(
                    "Fonte",
                    value=normalize_cell(row.get("Fonte", "")),
                    key=f"form_source_{record_id}",
                )
                authors_value = st.text_area(
                    "Autor(es)",
                    value=normalize_cell(row.get("Autor(es)", "")),
                    key=f"form_authors_{record_id}",
                )
                online_link_value = st.text_input(
                    "Link para o artigo online",
                    value=normalize_cell(row.get("Link para o artigo online", "")),
                    key=f"form_link_{record_id}",
                )

                dynamic_updates: Dict[str, str] = {}
                for column in st.session_state.dynamic_columns:
                    current_value = normalize_cell(row.get(column, ""))
                    options = st.session_state.autocomplete_options.get(column, [])
                    select_options = ["(vazio)"] + options
                    selected_index = 0
                    if current_value in options:
                        selected_index = select_options.index(current_value)
                    selected_option = st.selectbox(
                        f"{column} (seleção)",
                        options=select_options,
                        index=selected_index,
                        key=f"form_select_{column}_{record_id}",
                    )
                    manual_default = "" if current_value in options else current_value
                    manual_input = st.text_input(
                        f"{column} (manual)",
                        value=manual_default,
                        key=f"form_manual_{column}_{record_id}",
                    )
                    selected_value = "" if selected_option == "(vazio)" else selected_option
                    final_value = (manual_input or "").strip() or selected_value.strip()
                    dynamic_updates[column] = final_value

                submitted = st.form_submit_button("Salvar alterações")
                cancelled = st.form_submit_button("Cancelar", type="secondary")

            if submitted:
                safe_title = (title_value or "").strip()
                safe_year = (year_value or "").strip()
                safe_source = (source_value or "").strip()
                safe_authors = (authors_value or "").strip()
                safe_link = (online_link_value or "").strip()

                st.session_state.articles_df.at[record_id, "Título"] = safe_title
                st.session_state.articles_df.at[record_id, "Ano"] = safe_year
                st.session_state.articles_df.at[record_id, "Fonte"] = safe_source
                st.session_state.articles_df.at[record_id, "Autor(es)"] = safe_authors
                st.session_state.articles_df.at[record_id, "Link para o artigo online"] = safe_link
                for column, value in dynamic_updates.items():
                    st.session_state.articles_df.at[record_id, column] = value
                    if value and value not in st.session_state.autocomplete_options.get(column, []):
                        st.session_state.autocomplete_options.setdefault(column, []).append(value)

                article.title = safe_title
                article.year = safe_year
                article.source = safe_source
                article.authors = safe_authors
                article.online_link = safe_link

                st.session_state.keyword_counter = rebuild_keyword_counter(st.session_state.articles)
                persist_state()
                st.session_state.edit_modal_record_id = None
                st.success("Alterações salvas com sucesso.")
                st.rerun()

            if cancelled:
                st.session_state.edit_modal_record_id = None
                st.rerun()

        with right_col:
            if article.local_path and article.local_path.exists():
                try:
                    pdf_bytes = article.local_path.read_bytes()
                    pdf_base64 = base64.b64encode(pdf_bytes).decode("utf-8")
                    pdf_embed = (
                        f'<iframe src="data:application/pdf;base64,{pdf_base64}" '
                        'width="100%" height="600px" style="border:none;"></iframe>'
                    )
                    st.markdown(pdf_embed, unsafe_allow_html=True)
                except Exception:
                    st.warning("Não foi possível carregar o PDF vinculado.")
            else:
                st.info("Nenhum PDF vinculado para este artigo.")

    _show_modal()
# ---------------------------------------------------------------------------------
# Estado inicial
if "dynamic_columns" not in st.session_state:
    st.session_state.dynamic_columns = DEFAULT_DYNAMIC_COLUMNS.copy()
if "autocomplete_options" not in st.session_state:
    st.session_state.autocomplete_options = {k: v[:] for k, v in DEFAULT_AUTOCOMPLETE_OPTIONS.items()}
if "articles" not in st.session_state:
    st.session_state.articles = []
if "articles_df" not in st.session_state:
    st.session_state.articles_df = None
if "keyword_counter" not in st.session_state:
    st.session_state.keyword_counter = Counter()
if "state_loaded" not in st.session_state:
    st.session_state.state_loaded = False
if "edit_modal_record_id" not in st.session_state:
    st.session_state.edit_modal_record_id = None
if not st.session_state.state_loaded:
    load_persisted_state()
    st.session_state.state_loaded = True

st.title("Monitoramento de Artigos a partir de RIS")
st.write(
    "Carregue um arquivo `.ris` com referências das bases IEEE, ACM e ScienceDirect. "
    "O aplicativo organiza os registros e permite vincular PDFs locais para leitura rápida."
)

with st.sidebar:
    st.header("Configurações")
    output_dir_input = st.text_input(
        "Diretório dos PDFs",
        value=str(DEFAULT_OUTPUT_DIR),
        help="Pasta onde os PDFs serão procurados. Pode ser relativa ou absoluta.",
    )
    st.markdown("---")
    st.markdown("### Colunas dinâmicas")
    columns_input = st.text_area(
        "Nomes das colunas dinâmicas (uma por linha)",
        value="\n".join(st.session_state.dynamic_columns),
        height=180,
    )
    if st.button("Atualizar colunas dinâmicas"):
        new_columns = [col.strip() for col in columns_input.splitlines() if col.strip()]
        if not new_columns:
            st.warning("Informe ao menos uma coluna dinâmica.")
        else:
            st.session_state.dynamic_columns = new_columns
            if st.session_state.articles_df is not None:
                for column in new_columns:
                    if column not in st.session_state.articles_df.columns:
                        st.session_state.articles_df[column] = ""
                to_drop = [
                    column
                    for column in st.session_state.articles_df.columns
                    if column
                    not in {
                        "Excluir",
                        "Título",
                        "Ano",
                        "Fonte",
                        "Autor(es)",
                        "Link para o artigo online",
                        "Ler artigo baixado",
                    }
                    and column not in new_columns
                ]
                if to_drop:
                    st.session_state.articles_df.drop(columns=to_drop, inplace=True)
            persist_state()

    st.markdown("---")
    with st.expander("Sugestões de autocomplete"):
        for column in st.session_state.dynamic_columns:
            current_options = st.session_state.autocomplete_options.get(column, [])
            options_input = st.text_area(
                f"Opções para {column}",
                value="\n".join(current_options),
                height=120,
                key=f"autocomplete_{column}",
            )
            st.session_state.autocomplete_options[column] = [
                option.strip() for option in options_input.splitlines() if option.strip()
            ]

uploaded_file = st.file_uploader("Carregar arquivo .ris", type=["ris"]) 
process_file = st.button("Processar arquivo")

if process_file:
    if not uploaded_file:
        st.warning("Envie um arquivo .ris antes de processar.")
    else:
        articles, keyword_counter = load_articles_from_ris(uploaded_file.getvalue())
        st.session_state.articles = articles
        st.session_state.keyword_counter = keyword_counter
        st.session_state.articles_df = build_dataframe(articles, st.session_state.dynamic_columns)
        st.success(f"{len(articles)} artigo(s) encontrado(s) no arquivo.")
        persist_state()

if st.session_state.articles_df is not None:
    tabs = st.tabs(["Processamento", "Dashboard"])

    with tabs[0]:
        st.subheader("Resumo do arquivo")
        st.metric("Artigos detectados", len(st.session_state.articles))

        button_cols = st.columns(3)
        delete_selected_clicked = button_cols[0].button(
            "Excluir selecionados",
            type="secondary",
            use_container_width=True,
            key="delete_selected_button",
        )
        delete_all_clicked = button_cols[1].button(
            "Excluir todos os registros",
            type="secondary",
            use_container_width=True,
            key="delete_all_button",
        )
        link_pdfs_clicked = button_cols[2].button(
            "Vincular PDFs existentes",
            use_container_width=True,
            key="link_pdfs_button",
        )

        selected_record_id = None
        open_edit_clicked = False
        if not st.session_state.articles_df.empty:
            try:
                edit_cols = st.columns([3, 1], vertical_alignment="bottom")
                edit_button_container = edit_cols[1]
            except TypeError:
                edit_cols = st.columns([3, 1])
                edit_button_container = edit_cols[1]

            def format_record_option(idx: int) -> str:
                try:
                    row_local = st.session_state.articles_df.loc[idx]
                    title = normalize_cell(row_local.get("Título", "Sem título")) or "Sem título"
                    year = normalize_cell(row_local.get("Ano", ""))
                    year_display = f" ({year})" if year else ""
                    return f"{title}{year_display}"
                except Exception:
                    return str(idx)

            record_options = st.session_state.articles_df.index.tolist()
            with edit_cols[0]:
                selected_record_id = st.selectbox(
                    "Selecione um artigo para editar",
                    options=record_options,
                    format_func=format_record_option,
                    key="edit_select_record",
                )
            with edit_button_container:
                open_edit_clicked = st.button(
                    "Editar artigo",
                    use_container_width=True,
                    key="open_edit_button",
                )
        else:
            st.info("Nenhum registro disponível para edição.")

        dataframe = st.session_state.articles_df.copy()
        column_config = {
            "Excluir": st.column_config.CheckboxColumn(
                "🗑️",
                help="Marque para remover esta linha da lista.",
            ),
            "Título": st.column_config.TextColumn("Título"),
            "Ano": st.column_config.TextColumn("Ano"),
            "Fonte": st.column_config.TextColumn("Fonte"),
            "Autor(es)": st.column_config.TextColumn("Autor(es)"),
            "Link para o artigo online": st.column_config.LinkColumn(
                "Link para o artigo online",
                help="Abrirá o link no navegador padrão.",
            ),
            "Ler artigo baixado": st.column_config.TextColumn(
                "Ler artigo baixado",
                help="Indica se um PDF foi vinculado ao artigo.",
            ),
        }
        for column in st.session_state.dynamic_columns:
            column_config[column] = text_column_with_autocomplete(
                column,
                st.session_state.autocomplete_options.get(column, []),
            )
        display_columns = [
            "Excluir",
            "Título",
            "Ano",
            "Fonte",
            "Autor(es)",
            "Link para o artigo online",
            "Ler artigo baixado",
            *st.session_state.dynamic_columns,
        ]
        edited_df = st.data_editor(
            dataframe,
            column_config=column_config,
            num_rows="fixed",
            hide_index=True,
            use_container_width=True,
            column_order=display_columns,
        )
        edited_df.index = dataframe.index
        edited_df["Excluir"] = edited_df["Excluir"].fillna(False).astype(bool)
        st.session_state.articles_df = edited_df
        persist_state()

        if open_edit_clicked and selected_record_id is not None:
            st.session_state.edit_modal_record_id = int(selected_record_id)

        if delete_selected_clicked:
            rows_to_delete = [idx for idx, row in st.session_state.articles_df.iterrows() if row.get("Excluir")]
            if not rows_to_delete:
                st.info("Nenhum registro selecionado para exclusão.")
            else:
                st.session_state.articles = [
                    article
                    for article in st.session_state.articles
                    if article.record_id not in rows_to_delete
                ]
                updated_df = st.session_state.articles_df.drop(index=rows_to_delete)
                if not updated_df.empty:
                    updated_df = updated_df.copy()
                    updated_df.loc[:, "Excluir"] = False
                    st.session_state.articles_df = updated_df
                else:
                    st.session_state.articles_df = None
                st.session_state.keyword_counter = rebuild_keyword_counter(st.session_state.articles)
                persist_state()
                st.success(f"{len(rows_to_delete)} registro(s) excluído(s).")
                st.rerun()

        if delete_all_clicked:
            st.session_state.articles = []
            st.session_state.articles_df = None
            st.session_state.keyword_counter = Counter()
            persist_state()
            st.success("Todos os registros foram removidos.")
            st.rerun()

        if link_pdfs_clicked:
            if st.session_state.articles_df is None:
                st.warning("Carregue e processe um arquivo .ris antes de vincular PDFs.")
            else:
                output_dir = ensure_output_directory(output_dir_input)
                link_existing_pdfs(
                    st.session_state.articles,
                    st.session_state.articles_df,
                    output_dir,
                )
                st.success("Verificação concluída. Coluna 'Ler artigo baixado' atualizada.")
                persist_state()

        if st.session_state.edit_modal_record_id is not None:
            render_edit_modal(st.session_state.edit_modal_record_id)

    with tabs[1]:
        if st.session_state.articles_df.empty:
            st.info("Nenhum artigo processado até o momento.")
        else:
            render_dashboard(
                st.session_state.articles_df,
                st.session_state.keyword_counter,
                st.session_state.dynamic_columns,
            )
else:
    st.info("Faça o upload de um arquivo .ris e clique em 'Processar arquivo' para iniciar.")

persist_state()
