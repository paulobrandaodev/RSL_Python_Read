"""Streamlit app para baixar artigos a partir de arquivos RIS."""
from __future__ import annotations

import difflib
import io
import json
import re
from collections import Counter
from dataclasses import dataclass, field
import uuid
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
INVALID_TITLE_CHARS = re.compile(r'[<>:"/\\|?*]')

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


@dataclass
class RSLProject:
    project_id: str
    name: str
    description: str = ""
    dynamic_columns: List[str] = field(default_factory=list)
    autocomplete_options: Dict[str, List[str]] = field(default_factory=dict)
    articles: List[ArticleRecord] = field(default_factory=list)
    keyword_counter: Counter[str] = field(default_factory=Counter)
    articles_df: Optional[pd.DataFrame] = None


def clean_article_title(raw_title: str) -> str:
    """Remove caracteres proibidos para nomes de arquivos no Windows."""
    if not raw_title:
        return "Sem título"
    cleaned = INVALID_TITLE_CHARS.sub("", raw_title)
    cleaned = cleaned.replace("(", "").replace(")", "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    return cleaned or "Sem título"


def generate_project_id(name: str, existing_ids: Iterable[str]) -> str:
    base = re.sub(r"[^a-zA-Z0-9]+", "-", name.lower()).strip("-") or "rsl"
    candidate = base
    index = 1
    ids = set(existing_ids)
    while candidate in ids:
        candidate = f"{base}-{index}"
        index += 1
    return candidate


def ensure_session_state_initialized() -> None:
    if "projects" not in st.session_state:
        st.session_state.projects = {}
    if "current_project_id" not in st.session_state:
        st.session_state.current_project_id = None
    if "edit_modal_record_id" not in st.session_state:
        st.session_state.edit_modal_record_id = None
    if "state_loaded" not in st.session_state:
        st.session_state.state_loaded = False


def get_current_project() -> Optional[RSLProject]:
    project_id = st.session_state.get("current_project_id")
    if not project_id:
        return None
    return st.session_state.projects.get(project_id)


def set_current_project(project_id: str) -> None:
    st.session_state.current_project_id = project_id
    st.session_state.edit_modal_record_id = None


def create_project(name: str, description: str, *, use_defaults: bool = True) -> RSLProject:
    dynamic_columns = DEFAULT_DYNAMIC_COLUMNS.copy() if use_defaults else []
    autocomplete_options = {k: v[:] for k, v in DEFAULT_AUTOCOMPLETE_OPTIONS.items()} if use_defaults else {}
    project_id = generate_project_id(name or "RSL", st.session_state.projects.keys())
    return RSLProject(
        project_id=project_id,
        name=name or "RSL",
        description=description or "",
        dynamic_columns=dynamic_columns,
        autocomplete_options=autocomplete_options,
    )


def serialize_project(project: RSLProject) -> Dict[str, object]:
    dataframe_payload: Optional[Dict[str, Dict[str, object]]]
    if project.articles_df is not None:
        safe_df = project.articles_df.fillna("").copy()
        safe_df.index = safe_df.index.astype(str)
        dataframe_payload = {
            str(idx): {str(col): value for col, value in row.items()}
            for idx, row in safe_df.to_dict(orient="index").items()
        }
    else:
        dataframe_payload = None
    return {
        "project_id": project.project_id,
        "name": project.name,
        "description": project.description,
        "dynamic_columns": project.dynamic_columns,
        "autocomplete_options": project.autocomplete_options,
        "articles": [serialize_article(article) for article in project.articles],
        "dataframe": dataframe_payload,
        "keyword_counter": dict(project.keyword_counter),
    }


def deserialize_project(payload: Dict[str, object]) -> RSLProject:
    project_id = str(payload.get("project_id") or uuid.uuid4().hex)
    name = str(payload.get("name") or "RSL")
    description = str(payload.get("description") or "")

    dynamic_columns_payload = payload.get("dynamic_columns")
    if isinstance(dynamic_columns_payload, list) and dynamic_columns_payload:
        dynamic_columns = [str(column) for column in dynamic_columns_payload]
    else:
        dynamic_columns = DEFAULT_DYNAMIC_COLUMNS.copy()

    autocomplete_payload = payload.get("autocomplete_options")
    autocomplete_options: Dict[str, List[str]] = {}
    if isinstance(autocomplete_payload, dict):
        for key, values in autocomplete_payload.items():
            if isinstance(values, list):
                autocomplete_options[str(key)] = [str(value) for value in values]
    if not autocomplete_options:
        autocomplete_options = {k: v[:] for k, v in DEFAULT_AUTOCOMPLETE_OPTIONS.items()}

    articles_payload = payload.get("articles", [])
    if isinstance(articles_payload, list):
        articles = [deserialize_article(record) for record in articles_payload if isinstance(record, dict)]
    else:
        articles = []

    dataframe_payload = payload.get("dataframe")
    if isinstance(dataframe_payload, dict) and dataframe_payload:
        dataframe = pd.DataFrame.from_dict(dataframe_payload, orient="index")
        dataframe.index = dataframe.index.map(int)
        dataframe = apply_dataframe_defaults(dataframe, dynamic_columns)
    else:
        dataframe = None

    keyword_counter_payload = payload.get("keyword_counter", {})
    if isinstance(keyword_counter_payload, dict):
        keyword_counter = Counter({str(k): int(v) for k, v in keyword_counter_payload.items()})
    else:
        keyword_counter = Counter()
    if not keyword_counter and articles:
        keyword_counter = rebuild_keyword_counter(articles)

    project = RSLProject(
        project_id=project_id,
        name=name,
        description=description,
        dynamic_columns=dynamic_columns,
        autocomplete_options=autocomplete_options,
        articles=articles,
        keyword_counter=keyword_counter,
        articles_df=dataframe,
    )
    if project.articles and project.articles_df is None:
        rebuilt_df = build_dataframe(project.articles, project.dynamic_columns)
        project.articles_df = apply_dataframe_defaults(rebuilt_df, project.dynamic_columns)
        update_session_state_after_download(project.articles, project.articles_df)
    return project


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
    sanitized_title = clean_article_title(str(payload.get("title", "")))
    return ArticleRecord(
        record_id=record_id,
        title=sanitized_title,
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
    projects_payload = {
        project_id: serialize_project(project)
        for project_id, project in st.session_state.projects.items()
    }
    data = {
        "projects": projects_payload,
        "current_project_id": st.session_state.get("current_project_id"),
    }
    try:
        with STATE_FILE.open("w", encoding="utf-8") as handle:
            json.dump(data, handle, indent=2)
    except Exception:
        pass


def load_persisted_state() -> None:
    ensure_session_state_initialized()
    if not STATE_FILE.exists():
        if not st.session_state.projects:
            default_project = create_project("RSL Principal", "")
            st.session_state.projects[default_project.project_id] = default_project
            set_current_project(default_project.project_id)
        return
    try:
        with STATE_FILE.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
    except Exception:
        if not st.session_state.projects:
            default_project = create_project("RSL Principal", "")
            st.session_state.projects[default_project.project_id] = default_project
            set_current_project(default_project.project_id)
        return

    projects_payload = payload.get("projects") if isinstance(payload, dict) else None
    if isinstance(projects_payload, dict) and projects_payload:
        for raw_project in projects_payload.values():
            if isinstance(raw_project, dict):
                project = deserialize_project(raw_project)
                st.session_state.projects[project.project_id] = project
    else:
        legacy_payload = {
            "project_id": "rsl-principal",
            "name": payload.get("name", "RSL Principal") if isinstance(payload, dict) else "RSL Principal",
            "description": payload.get("description", "") if isinstance(payload, dict) else "",
            "dynamic_columns": payload.get("dynamic_columns") if isinstance(payload, dict) else None,
            "autocomplete_options": payload.get("autocomplete_options") if isinstance(payload, dict) else None,
            "articles": payload.get("articles") if isinstance(payload, dict) else None,
            "dataframe": payload.get("dataframe") if isinstance(payload, dict) else None,
            "keyword_counter": payload.get("keyword_counter") if isinstance(payload, dict) else None,
        }
        project = deserialize_project(legacy_payload)
        st.session_state.projects[project.project_id] = project

    current_project_id = payload.get("current_project_id") if isinstance(payload, dict) else None
    if isinstance(current_project_id, str) and current_project_id in st.session_state.projects:
        set_current_project(current_project_id)
    elif st.session_state.projects:
        first_project = next(iter(st.session_state.projects.values()))
        set_current_project(first_project.project_id)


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


def link_existing_pdfs(project: RSLProject, output_dir: Path) -> None:
    if project.articles_df is None:
        return
    for article in project.articles:
        match = find_matching_pdf(article, output_dir)
        if match:
            article.local_path = match
        else:
            article.local_path = None
    update_session_state_after_download(project.articles, project.articles_df)
    persist_state()
def load_articles_from_ris(file_bytes: bytes) -> Tuple[List[ArticleRecord], Counter[str]]:
    """Converte o arquivo RIS em registros estruturados."""
    text_buffer = io.StringIO(file_bytes.decode("utf-8", errors="ignore"))
    entries = rispy.load(text_buffer)
    articles: List[ArticleRecord] = []
    keyword_counter: Counter[str] = Counter()
    for idx, entry in enumerate(entries):
        urls = ensure_list(entry.get("url")) + ensure_list(entry.get("link"))
        urls = [url.strip() for url in urls if url]
        raw_title = coalesce_string((entry.get("title"), entry.get("primary_title")))
        title = clean_article_title(raw_title)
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


def get_article_by_record_id(project: RSLProject, record_id: int) -> Optional[ArticleRecord]:
    for article in project.articles:
        if article.record_id == record_id:
            return article
    return None


def render_edit_modal(project: RSLProject, record_id: int) -> None:
    dataframe = project.articles_df
    if dataframe is None:
        st.session_state.edit_modal_record_id = None
        return
    if record_id not in dataframe.index:
        st.session_state.edit_modal_record_id = None
        return
    article = get_article_by_record_id(project, record_id)
    if article is None:
        st.session_state.edit_modal_record_id = None
        return

    row = dataframe.loc[record_id]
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
                for column in project.dynamic_columns:
                    current_value = normalize_cell(row.get(column, ""))
                    options = project.autocomplete_options.get(column, [])
                    select_options = ["(vazio)"] + options
                    selected_index = 0
                    if current_value in options:
                        selected_index = select_options.index(current_value)
                    selected_option = st.selectbox(
                        f"{column} (seleção)",
                        options=select_options,
                        index=selected_index,
                        key=f"form_select_{project.project_id}_{column}_{record_id}",
                    )
                    manual_default = "" if current_value in options else current_value
                    manual_input = st.text_input(
                        f"{column} (manual)",
                        value=manual_default,
                        key=f"form_manual_{project.project_id}_{column}_{record_id}",
                    )
                    selected_value = "" if selected_option == "(vazio)" else selected_option
                    final_value = (manual_input or "").strip() or selected_value.strip()
                    dynamic_updates[column] = final_value

                submitted = st.form_submit_button("Salvar alterações")
                cancelled = st.form_submit_button("Cancelar", type="secondary")

            if submitted:
                safe_title = clean_article_title((title_value or "").strip())
                safe_year = (year_value or "").strip()
                safe_source = (source_value or "").strip()
                safe_authors = (authors_value or "").strip()
                safe_link = (online_link_value or "").strip()

                dataframe.at[record_id, "Título"] = safe_title
                dataframe.at[record_id, "Ano"] = safe_year
                dataframe.at[record_id, "Fonte"] = safe_source
                dataframe.at[record_id, "Autor(es)"] = safe_authors
                dataframe.at[record_id, "Link para o artigo online"] = safe_link
                for column, value in dynamic_updates.items():
                    dataframe.at[record_id, column] = value
                    if value and value not in project.autocomplete_options.get(column, []):
                        project.autocomplete_options.setdefault(column, []).append(value)

                article.title = safe_title
                article.year = safe_year
                article.source = safe_source
                article.authors = safe_authors
                article.online_link = safe_link

                project.keyword_counter = rebuild_keyword_counter(project.articles)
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
ensure_session_state_initialized()
if not st.session_state.state_loaded:
    load_persisted_state()
    st.session_state.state_loaded = True
    persist_state()

current_project = get_current_project()
if current_project is None:
    default_project = create_project("RSL Principal", "")
    st.session_state.projects[default_project.project_id] = default_project
    set_current_project(default_project.project_id)
    current_project = default_project
    persist_state()

if "pdf_output_dir" not in st.session_state:
    st.session_state.pdf_output_dir = str(DEFAULT_OUTPUT_DIR)

st.title("Monitoramento de Artigos a partir de RIS")
st.write(
    "Carregue um arquivo `.ris` com referências das bases IEEE, ACM e ScienceDirect. "
    "O aplicativo organiza os registros e permite vincular PDFs locais para leitura rápida."
)
st.markdown(f"**RSL ativa:** {current_project.name}")
if current_project.description:
    st.caption(current_project.description)

with st.sidebar:
    st.header("Projetos RSL")
    project_ids = list(st.session_state.projects.keys())
    if project_ids:
        current_index = project_ids.index(current_project.project_id)
        selected_project_id = st.selectbox(
            "Selecione uma RSL",
            options=project_ids,
            index=current_index,
            format_func=lambda pid: st.session_state.projects[pid].name,
            key="project_selector",
        )
        if selected_project_id != current_project.project_id:
            set_current_project(selected_project_id)
            persist_state()
            st.rerun()

    with st.expander("Criar nova RSL"):
        with st.form("new_project_form"):
            new_name = st.text_input("Título", value="")
            new_description = st.text_area("Descrição", value="", height=80)
            create_clicked = st.form_submit_button("Criar RSL")
        if create_clicked:
            if not new_name.strip():
                st.warning("Informe um título para a nova RSL.")
            else:
                new_project = create_project(new_name.strip(), new_description.strip())
                st.session_state.projects[new_project.project_id] = new_project
                set_current_project(new_project.project_id)
                persist_state()
                st.success(f"RSL '{new_project.name}' criada.")
                st.rerun()

    updated_name = st.text_input(
        "Título da RSL atual",
        value=current_project.name,
        key=f"project_title_{current_project.project_id}",
    )
    if updated_name.strip() != current_project.name:
        current_project.name = updated_name.strip() or "RSL"
        st.session_state[f"project_title_{current_project.project_id}"] = current_project.name
        persist_state()

    updated_description = st.text_area(
        "Descrição",
        value=current_project.description,
        height=80,
        key=f"project_description_{current_project.project_id}",
    )
    if updated_description != current_project.description:
        current_project.description = updated_description
        st.session_state[f"project_description_{current_project.project_id}"] = current_project.description
        persist_state()

    st.markdown("---")
    output_dir_input = st.text_input(
        "Diretório dos PDFs",
        value=st.session_state.pdf_output_dir,
        help="Pasta onde os PDFs serão procurados. Pode ser relativa ou absoluta.",
        key="pdf_dir_input",
    )
    if output_dir_input != st.session_state.pdf_output_dir:
        st.session_state.pdf_output_dir = output_dir_input

    st.markdown("### Colunas dinâmicas")
    columns_input = st.text_area(
        "Nomes das colunas dinâmicas (uma por linha)",
        value="\n".join(current_project.dynamic_columns),
        height=180,
        key=f"dynamic_columns_{current_project.project_id}",
    )
    if st.button("Atualizar colunas dinâmicas", key=f"update_columns_{current_project.project_id}"):
        new_columns = [col.strip() for col in columns_input.splitlines() if col.strip()]
        if not new_columns:
            st.warning("Informe ao menos uma coluna dinâmica.")
        else:
            current_project.dynamic_columns = new_columns
            current_project.autocomplete_options = {
                column: current_project.autocomplete_options.get(column, [])
                for column in new_columns
            }
            st.session_state[f"dynamic_columns_{current_project.project_id}"] = "\n".join(new_columns)
            if current_project.articles_df is not None:
                for column in new_columns:
                    if column not in current_project.articles_df.columns:
                        current_project.articles_df[column] = ""
                to_drop = [
                    column
                    for column in current_project.articles_df.columns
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
                    current_project.articles_df.drop(columns=to_drop, inplace=True)
            persist_state()

    st.markdown("---")
    with st.expander("Sugestões de autocomplete"):
        persist_autocomplete = False
        for column in current_project.dynamic_columns:
            current_options = current_project.autocomplete_options.get(column, [])
            options_input = st.text_area(
                f"Opções para {column}",
                value="\n".join(current_options),
                height=120,
                key=f"autocomplete_{current_project.project_id}_{column}",
            )
            normalized = [option.strip() for option in options_input.splitlines() if option.strip()]
            if normalized != current_options:
                current_project.autocomplete_options[column] = normalized
                st.session_state[f"autocomplete_{current_project.project_id}_{column}"] = "\n".join(normalized)
                persist_autocomplete = True
        if persist_autocomplete:
            persist_state()

uploaded_file = st.file_uploader("Carregar arquivo .ris", type=["ris"]) 
process_file = st.button("Processar arquivo", key=f"process_file_{current_project.project_id}")

if process_file:
    if not uploaded_file:
        st.warning("Envie um arquivo .ris antes de processar.")
    else:
        articles, keyword_counter = load_articles_from_ris(uploaded_file.getvalue())
        current_project.articles = articles
        current_project.keyword_counter = keyword_counter
        current_project.articles_df = build_dataframe(articles, current_project.dynamic_columns)
        current_project.articles_df = apply_dataframe_defaults(current_project.articles_df, current_project.dynamic_columns)
        persist_state()
        st.success(f"{len(articles)} artigo(s) encontrado(s) no arquivo.")

if current_project.articles_df is not None:
    tabs = st.tabs(["Processamento", "Dashboard"])

    with tabs[0]:
        st.subheader("Resumo do arquivo")
        st.metric("Artigos detectados", len(current_project.articles))

        button_cols = st.columns(3)
        delete_selected_clicked = button_cols[0].button(
            "Excluir selecionados",
            type="secondary",
            use_container_width=True,
            key=f"delete_selected_button_{current_project.project_id}",
        )
        delete_all_clicked = button_cols[1].button(
            "Excluir todos os registros",
            type="secondary",
            use_container_width=True,
            key=f"delete_all_button_{current_project.project_id}",
        )
        link_pdfs_clicked = button_cols[2].button(
            "Vincular PDFs existentes",
            use_container_width=True,
            key=f"link_pdfs_button_{current_project.project_id}",
        )

        selected_record_id = None
        open_edit_clicked = False
        project_df = current_project.articles_df
        if not project_df.empty:
            try:
                edit_cols = st.columns([3, 1], vertical_alignment="bottom")
                edit_button_container = edit_cols[1]
            except TypeError:
                edit_cols = st.columns([3, 1])
                edit_button_container = edit_cols[1]

            def format_record_option(idx: int) -> str:
                try:
                    row_local = project_df.loc[idx]
                    title = normalize_cell(row_local.get("Título", "Sem título")) or "Sem título"
                    year = normalize_cell(row_local.get("Ano", ""))
                    year_display = f" ({year})" if year else ""
                    return f"{title}{year_display}"
                except Exception:
                    return str(idx)

            record_options = project_df.index.tolist()
            with edit_cols[0]:
                selected_record_id = st.selectbox(
                    "Selecione um artigo para editar",
                    options=record_options,
                    format_func=format_record_option,
                    key=f"edit_select_record_{current_project.project_id}",
                )
            with edit_button_container:
                open_edit_clicked = st.button(
                    "Editar artigo",
                    use_container_width=True,
                    key=f"open_edit_button_{current_project.project_id}",
                )
        else:
            st.info("Nenhum registro disponível para edição.")

        dataframe = project_df.copy()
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
        for column in current_project.dynamic_columns:
            column_config[column] = text_column_with_autocomplete(
                column,
                current_project.autocomplete_options.get(column, []),
            )
        display_columns = [
            "Excluir",
            "Título",
            "Ano",
            "Fonte",
            "Autor(es)",
            "Link para o artigo online",
            "Ler artigo baixado",
            *current_project.dynamic_columns,
        ]
        edited_df = st.data_editor(
            dataframe,
            column_config=column_config,
            num_rows="fixed",
            hide_index=True,
            use_container_width=True,
            column_order=display_columns,
            key=f"data_editor_{current_project.project_id}",
        )
        edited_df.index = dataframe.index
        edited_df["Excluir"] = edited_df["Excluir"].fillna(False).astype(bool)
        current_project.articles_df = edited_df
        persist_state()

        if open_edit_clicked and selected_record_id is not None:
            st.session_state.edit_modal_record_id = int(selected_record_id)

        if delete_selected_clicked:
            rows_to_delete = [idx for idx, row in current_project.articles_df.iterrows() if row.get("Excluir")]
            if not rows_to_delete:
                st.info("Nenhum registro selecionado para exclusão.")
            else:
                current_project.articles = [
                    article
                    for article in current_project.articles
                    if article.record_id not in rows_to_delete
                ]
                updated_df = current_project.articles_df.drop(index=rows_to_delete)
                if not updated_df.empty:
                    updated_df = updated_df.copy()
                    updated_df.loc[:, "Excluir"] = False
                    current_project.articles_df = updated_df
                else:
                    current_project.articles_df = None
                current_project.keyword_counter = rebuild_keyword_counter(current_project.articles)
                persist_state()
                st.success(f"{len(rows_to_delete)} registro(s) excluído(s).")
                st.rerun()

        if delete_all_clicked:
            current_project.articles = []
            current_project.articles_df = None
            current_project.keyword_counter = Counter()
            persist_state()
            st.success("Todos os registros foram removidos.")
            st.rerun()

        if link_pdfs_clicked:
            if current_project.articles_df is None:
                st.warning("Carregue e processe um arquivo .ris antes de vincular PDFs.")
            else:
                output_dir = ensure_output_directory(output_dir_input or str(DEFAULT_OUTPUT_DIR))
                link_existing_pdfs(current_project, output_dir)
                st.success("Verificação concluída. Coluna 'Ler artigo baixado' atualizada.")

        if st.session_state.edit_modal_record_id is not None:
            render_edit_modal(current_project, st.session_state.edit_modal_record_id)

    with tabs[1]:
        if current_project.articles_df.empty:
            st.info("Nenhum artigo processado até o momento.")
        else:
            render_dashboard(
                current_project.articles_df,
                current_project.keyword_counter,
                current_project.dynamic_columns,
            )
else:
    st.info("Faça o upload de um arquivo .ris e clique em 'Processar arquivo' para iniciar.")

persist_state()
