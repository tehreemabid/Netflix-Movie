"""ReelScope - Netflix Movie Intelligence App.

Run with:  streamlit run app.py
"""
import html
import io
import re
from pathlib import Path

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

# ----------------------------------------------------------------------------
# Settings
# ----------------------------------------------------------------------------
RED, WHITE, GREY = "#E50914", "#FFFFFF", "#8C8C8C"
DEFAULT_FILE = Path(__file__).parent / "netflix_data.csv"

# Each standard field and the column names it may appear under.
ALIASES = {
    "title": ["title", "name", "movie_title", "movie", "show_title"],
    "type": ["type", "content_type", "category"],
    "platform": ["platform", "network", "streaming_service"],
    "country": ["country", "countries", "production_country"],
    "release_year": ["release_year", "year", "released_year", "release_date"],
    "genre": ["genre", "genres", "listed_in"],
    "age_rating": ["age_rating", "certificate", "maturity_rating", "rating"],
    "duration": ["duration", "runtime", "duration_min", "length"],
    "imdb_rating": ["imdb_rating", "imdb_score", "imdb"],
    "trp_rating": ["trp_rating", "trp"],
    "viewers_millions": ["estimated_viewers_millions", "viewers_millions"],
    "date_added": ["date_added", "added_date"],
}
NUMBER_FIELDS = ["imdb_rating", "trp_rating", "viewers_millions"]
TEXT_FIELDS = ["type", "platform", "country", "genre", "age_rating", "duration"]

# Known spelling variants. Add your own here.
COUNTRY_FIXES = {"usa": "United States", "u.s.a": "United States", "us": "United States",
                 "u.s.": "United States", "uk": "United Kingdom", "u.k.": "United Kingdom",
                 "indai": "India", "south krea": "South Korea"}
NUMBER_WORDS = {"twenty twenty": 2020}


# ----------------------------------------------------------------------------
# Loading and cleaning
# ----------------------------------------------------------------------------
@st.cache_data(show_spinner=False)
def read_csv(file_bytes: bytes) -> pd.DataFrame:
    """Read a CSV, trying two common text encodings."""
    try:
        return pd.read_csv(io.BytesIO(file_bytes), encoding="utf-8-sig", dtype=str)
    except UnicodeDecodeError:
        return pd.read_csv(io.BytesIO(file_bytes), encoding="latin-1", dtype=str)


def detect_columns(raw: pd.DataFrame) -> dict:
    """Match the file's column names to the fields the app understands."""
    lookup = {re.sub(r"[^a-z0-9]+", "_", c.strip().lower()).strip("_"): c for c in raw.columns}
    found = {}
    for field, names in ALIASES.items():
        for name in names:
            if name in lookup and lookup[name] not in found.values():
                found[field] = lookup[name]
                break
    return found


def fix_platform(value: str) -> str:
    return "Netflix" if value.lower() == "netflix" else value


def split_values(value: str, pattern: str) -> list:
    return [part.strip() for part in re.split(pattern, value) if part.strip()]


def fix_countries(value: str) -> str:
    parts = split_values(value, r"[,/]")
    return ", ".join(COUNTRY_FIXES.get(p.lower(), p) for p in parts)


def fix_genres(value: str) -> str:
    cleaned = []
    for part in split_values(value, r"[,/|]"):
        part = re.sub(r"(?i)\bsci[\s-]*fi\b", "Sci-Fi", part)
        if part.islower():
            part = part.title()
        cleaned.append(part)
    return " / ".join(cleaned)


def fix_age(value: str) -> str:
    value = re.sub(r"(?i)^tv[\s-]*", "TV-", value)
    return re.sub(r"(?i)^u[\s/]*a\s*", "U/A ", value).strip()


def fix_year(value):
    if pd.isna(value):
        return pd.NA
    text = str(value).strip().lower()
    if text in NUMBER_WORDS:
        return NUMBER_WORDS[text]
    match = re.search(r"(18|19|20)\d{2}", text)
    return int(match.group()) if match else pd.NA


def minutes_from(value: str, column_name: str):
    """Return the runtime in minutes, or NaN if the value is not a runtime."""
    text = str(value).lower()
    match = re.search(r"(\d+(?:\.\d+)?)\s*min", text)
    if match:
        return float(match.group(1))
    # A bare number counts only when the column name says it holds minutes.
    if re.search(r"min|runtime", column_name.lower()) and re.fullmatch(r"\d+(\.\d+)?", text):
        return float(text)
    return float("nan")


@st.cache_data(show_spinner=False)
def clean_data(raw: pd.DataFrame, mapping: dict):
    """Return (clean data, report of what was changed)."""
    df = pd.DataFrame(index=raw.index)
    for field, column in mapping.items():
        df[field] = raw[column]

    # Keep any extra columns from the file so the download does not lose them.
    for column in raw.columns:
        if column not in mapping.values() and column not in df.columns:
            df[column] = raw[column]

    for column in df.columns:
        df[column] = df[column].str.strip().replace("", pd.NA)

    if "title" in df:
        df["title"] = df["title"].map(
            lambda t: t.title() if isinstance(t, str) and t.islower() else t)
    for field, fixer in [("platform", fix_platform), ("country", fix_countries),
                         ("genre", fix_genres), ("age_rating", fix_age)]:
        if field in df:
            df[field] = df[field].map(fixer, na_action="ignore")
    if "type" in df:
        df["type"] = df["type"].map(
            lambda v: {"movie": "Movie", "tv show": "TV Show"}.get(v.lower(), v),
            na_action="ignore")
    if "release_year" in df:
        df["release_year"] = df["release_year"].map(fix_year).astype("Int64")
    for field in NUMBER_FIELDS:
        if field in df:
            df[field] = pd.to_numeric(df[field], errors="coerce")
    if "duration" in df:
        df["duration"] = df["duration"].str.replace(
            r"(?i)\b(\d+)\s*seasons?\b",
            lambda m: f"{m[1]} Season" + ("" if m[1] == "1" else "s"), regex=True)

    rows_before = len(df)
    df = df.drop_duplicates().reset_index(drop=True)
    duplicates = rows_before - len(df)

    missing = {c: int(n) for c, n in df.isna().sum().items() if n}

    if "duration" in df:
        df["minutes"] = [minutes_from(v, mapping["duration"]) for v in df["duration"]]
    else:
        df["minutes"] = float("nan")

    # If there is no type column, work it out from the duration text.
    if "type" not in df and "duration" in df:
        season = df["duration"].str.contains("season|episode", case=False, na=False)
        df["type"] = pd.NA
        df.loc[season, "type"] = "TV Show"
        df.loc[df["minutes"].notna(), "type"] = "Movie"

    for field in TEXT_FIELDS:
        if field in df:
            df[field] = df[field].fillna("Unknown")
    if "title" in df:
        df["title"] = df["title"].fillna("Untitled")

    report = {"rows_before": rows_before, "duplicates": duplicates, "missing": missing}
    return df, report


# ----------------------------------------------------------------------------
# Analysis helpers
# ----------------------------------------------------------------------------
def has(df: pd.DataFrame, field: str) -> bool:
    return field in df and df[field].notna().any()


def count_values(df: pd.DataFrame, field: str, separator: str) -> pd.Series:
    """Count items in a column where one cell can hold several values."""
    if field not in df:
        return pd.Series(dtype=int)
    values = df[field].dropna().str.split(separator).explode().str.strip()
    return values[~values.isin(["Unknown", ""])].value_counts()


def movie_runtimes(df: pd.DataFrame, include_mislabelled: bool) -> pd.DataFrame:
    """Rows that have a runtime and count as movies."""
    rows = df[df["minutes"].notna()]
    if not include_mislabelled and "type" in rows:
        rows = rows[rows["type"].isin(["Movie", "Unknown"]) | rows["type"].isna()]
    return rows


def rank_by_runtime(movies: pd.DataFrame, longest: bool, n: int = 10) -> pd.DataFrame:
    """Sort by runtime. Ties go to the newest release, then A to Z."""
    columns, order = ["minutes"], [not longest]
    for field, ascending in [("release_year", False), ("title", True)]:
        if field in movies:
            columns.append(field)
            order.append(ascending)
    return movies.sort_values(columns, ascending=order).head(n)


def tie_note(movies: pd.DataFrame, picked: pd.DataFrame, longest: bool) -> str:
    """Explain when the top N is only a slice of a bigger tie."""
    if picked.empty:
        return ""
    edge = picked["minutes"].min() if longest else picked["minutes"].max()
    tied = int((movies["minutes"] == edge).sum())
    shown = int((picked["minutes"] == edge).sum())
    if tied <= shown:
        return ""
    return (f"{tied} movies run exactly {edge:g} minutes and {shown} of them are shown. "
            "Ties are ordered by newest release year, then title.")


def build_insights(df: pd.DataFrame) -> list:
    notes = []
    if has(df, "type"):
        share = df["type"].value_counts(normalize=True)
        notes.append(("Content mix", f"{share.index[0]} is the largest group at {share.iloc[0]:.0%} of rows."))
    genres = count_values(df, "genre", " / ")
    if not genres.empty:
        notes.append(("Leading genre", f"{genres.index[0]} appears in {genres.iloc[0]} rows."))
    countries = count_values(df, "country", ", ")
    if not countries.empty:
        notes.append(("Leading country", f"{countries.index[0]} has {countries.iloc[0]} rows."))
    if has(df, "release_year"):
        years = df["release_year"].dropna()
        counts = years.value_counts()
        peaks = sorted(int(y) for y in counts[counts == counts.max()].index)
        notes.append(("Busiest release year", f"{', '.join(map(str, peaks))} ({counts.max()} rows each)."
                      if len(peaks) > 1 else f"{peaks[0]} with {counts.max()} rows."))
        recent = (years >= years.max() - 4).mean()
        notes.append(("Recency", f"{recent:.0%} of rows were released from {years.max() - 4} to {years.max()}."))
    runtimes = movie_runtimes(df, False)["minutes"]
    if not runtimes.empty:
        values = sorted(runtimes.unique())
        if len(values) <= 3:
            text = "Movie runtimes take only these values: " + ", ".join(f"{v:g}" for v in values) + " min."
        else:
            text = f"The median movie runs {runtimes.median():g} min ({values[0]:g} to {values[-1]:g})."
        notes.append(("Runtime", text))
    return notes


# ----------------------------------------------------------------------------
# Look and feel
# ----------------------------------------------------------------------------
CSS = """
<style>
.stApp {background: radial-gradient(1100px 500px at 85% -10%, #3a0508 0%, #0b0b0b 60%); color:#fff;}
[data-testid="stHeader"] {background: transparent;}
[data-testid="stSidebar"] {background:#000; border-right:1px solid #2a2a2a;}
.block-container {max-width:1300px; padding-top:2.5rem;}
.brand {font-size:1.9rem; font-weight:900; letter-spacing:.06em; color:#E50914;}
.brand span {color:#fff;}
.hero {border-left:6px solid #E50914; padding:.2rem 0 .2rem 1rem; margin-bottom:1.4rem;}
.hero h1 {font-size:clamp(1.7rem,4vw,2.8rem); margin:0; padding:0; font-weight:900;}
.hero p {color:#b3b3b3; margin:.3rem 0 0;}
.grid {display:grid; gap:14px; grid-template-columns:repeat(auto-fill,minmax(210px,1fr)); margin-bottom:1.2rem;}
.kpi {background:linear-gradient(160deg,#1f1f1f,#121212); border:1px solid #2c2c2c;
      border-top:3px solid #E50914; border-radius:10px; padding:16px 18px;}
.kpi small {color:#b3b3b3; text-transform:uppercase; letter-spacing:.1em; font-size:.7rem;}
.kpi b {display:block; font-size:2rem; line-height:1.2;}
.card {position:relative; overflow:hidden; min-height:170px; border-radius:10px; padding:16px;
       background:linear-gradient(150deg,#2b0a0c 0%,#141414 55%); border:1px solid #2c2c2c;
       transition:transform .2s, border-color .2s;}
.card:hover {transform:translateY(-4px); border-color:#E50914;}
.card .rank {position:absolute; right:6px; bottom:-28px; font-size:7.5rem; font-weight:900;
             color:transparent; -webkit-text-stroke:2px rgba(229,9,20,.55);}
.card h4 {margin:0 0 .5rem; padding:0; font-size:1.05rem; position:relative;}
.card .big {font-size:1.5rem; font-weight:800; position:relative;}
.card .meta {color:#b3b3b3; font-size:.82rem; line-height:1.6; position:relative;}
.pill {display:inline-block; background:#E50914; color:#fff; border-radius:4px;
       padding:1px 8px; font-size:.7rem; font-weight:700; margin-bottom:8px;}
.insight {background:#161616; border-radius:10px; padding:14px 16px; border-left:3px solid #E50914;}
.insight b {color:#E50914; display:block; font-size:.75rem; text-transform:uppercase; letter-spacing:.08em;}
.stDownloadButton button, .stButton button {background:#E50914; color:#fff; border:0; font-weight:700;}
.stDownloadButton button:hover, .stButton button:hover {background:#b80710; color:#fff;}
</style>
"""


def esc(value) -> str:
    """Make file text safe to place inside HTML (and stop $ being read as maths)."""
    return html.escape("Unknown" if pd.isna(value) else str(value)).replace("$", "&#36;")


def hero(title: str, subtitle: str):
    st.markdown(f'<div class="hero"><h1>{esc(title)}</h1><p>{esc(subtitle)}</p></div>',
                unsafe_allow_html=True)


def grid(blocks: list):
    st.markdown(f'<div class="grid">{"".join(blocks)}</div>', unsafe_allow_html=True)


def kpis(items: list):
    grid([f'<div class="kpi"><small>{esc(k)}</small><b>{esc(v)}</b></div>' for k, v in items])


def movie_card(row: pd.Series, rank: int = None) -> str:
    badge = f'<span class="pill">{esc(row["type"])}</span>' if "type" in row else ""
    number = f'<div class="rank">{rank}</div>' if rank else ""
    facts = [row.get(f) for f in ["release_year", "genre", "country"] if f in row]
    meta = " &bull; ".join(esc(v) for v in facts)
    duration = f"{row['minutes']:g} min" if pd.notna(row["minutes"]) else row.get("duration", "")
    extra = []
    if "age_rating" in row:
        extra.append(f"Age rating: {esc(row['age_rating'])}")
    if "imdb_rating" in row:
        score = row["imdb_rating"]
        extra.append("IMDb (from file): " + ("Unknown" if pd.isna(score) else f"{score:g}"))
    return (f'<div class="card">{number}{badge}<h4>{esc(row.get("title", "Untitled"))}</h4>'
            f'<div class="big">{esc(duration)}</div><div class="meta">{meta}<br>{"<br>".join(extra)}</div></div>')


def style_figure(fig, height: int = 420):
    fig.update_layout(
        template="plotly_dark", height=height, paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)", font=dict(color=WHITE),
        margin=dict(l=10, r=30, t=50, b=10), legend_title_text="")
    fig.update_xaxes(gridcolor="#262626")
    fig.update_yaxes(gridcolor="#262626")
    return fig


def show(fig, key: str):
    st.plotly_chart(fig, width="stretch", theme=None, key=key,
                    config={"displayModeBar": False})


def bar_chart(counts: pd.Series, title: str, key: str):
    """Horizontal bar chart with the largest value on top."""
    if counts.empty:
        st.info(f"No data available for: {title}")
        return
    data = counts.rename_axis("label").reset_index(name="count").iloc[::-1]
    fig = px.bar(data, x="count", y="label", orientation="h", text="count",
                 title=title, color_discrete_sequence=[RED])
    fig.update_traces(textposition="outside", cliponaxis=False)
    fig.update_layout(xaxis_title="Rows", yaxis_title="")
    fig.update_yaxes(type="category", automargin=True)
    show(style_figure(fig, max(320, 34 * len(data) + 90)), key)


# ----------------------------------------------------------------------------
# Pages
# ----------------------------------------------------------------------------
def page_overview(df):
    hero("Catalogue at a glance", "Live numbers from your file, following the sidebar filters.")
    items = [("Titles (rows)", len(df))]
    if has(df, "type"):
        items += [("Movies", int((df["type"] == "Movie").sum())),
                  ("TV Shows", int((df["type"] == "TV Show").sum()))]
    if "country" in df:
        items.append(("Countries", len(count_values(df, "country", ", "))))
    if "genre" in df:
        items.append(("Genres", len(count_values(df, "genre", " / "))))
    kpis(items)

    st.subheader("Automatic insights")
    grid([f'<div class="insight"><b>{esc(k)}</b>{esc(v)}</div>' for k, v in build_insights(df)])

    left, right = st.columns(2)
    with left:
        bar_chart(count_values(df, "genre", " / ").head(8), "Top genres", "home_genres")
    with right:
        bar_chart(count_values(df, "country", ", ").head(8), "Top countries", "home_countries")


def page_rankings(df):
    hero("Smart movie ranking", "Ranked by runtime, the duration metric in your file.")
    include = st.toggle("Include rows labelled TV Show that list a runtime in minutes", value=False)
    movies = movie_runtimes(df, include)
    if movies.empty:
        st.warning("No movie runtimes found. This page needs a duration column with minutes.")
        return

    for tab, longest, label in zip(st.tabs(["Top 10 longest", "10 shortest"]),
                                   [True, False], ["longest", "shortest"]):
        with tab:
            picked = rank_by_runtime(movies, longest)
            note = tie_note(movies, picked, longest)
            if note:
                st.info(note)
            grid([movie_card(row, i) for i, (_, row) in enumerate(picked.iterrows(), 1)])
            table = picked[[c for c in ["title", "minutes", "release_year"] if c in picked]].copy()
            table.insert(0, "rank", range(1, len(table) + 1))
            st.dataframe(table, hide_index=True, width="stretch")
            everyone = rank_by_runtime(movies, longest, len(movies))
            st.download_button(f"Download all {len(movies)} movies, {label} first",
                               everyone.to_csv(index=False).encode("utf-8-sig"),
                               f"movies_{label}_first.csv", "text/csv", key=f"dl_{label}")


def page_search(df):
    hero("Movie search engine", "Search by any part of a title. Capitals do not matter.")
    if "title" not in df:
        st.warning("Search needs a title column.")
        return
    query = st.text_input("Title", placeholder="Try: squid, lupin, dark").strip()
    movies_only = "type" in df and st.checkbox("Movies only", value=False)
    pool = df[df["type"] == "Movie"] if movies_only else df

    if not query:
        st.caption(f"Type a title to search {len(pool)} rows.")
        if not pool.empty and st.button("Surprise me"):
            grid([movie_card(pool.sample(1).iloc[0])])
        return

    results = pool[pool["title"].str.contains(query, case=False, regex=False, na=False)]
    if results.empty:
        st.warning("No title matches that search. Check the spelling or clear the sidebar filters.")
        return
    st.success(f"{len(results)} matching row(s)")
    grid([movie_card(row) for _, row in results.head(24).iterrows()])
    if len(results) > 24:
        st.caption("Showing the first 24 cards. The table below has every match.")
    wanted = ["title", "type", "release_year", "genre", "country", "duration",
              "age_rating", "imdb_rating", "platform"]
    st.dataframe(results[[c for c in wanted if c in results]], hide_index=True, width="stretch")


def page_analytics(df):
    hero("Smart analytics", "Genres, countries and release years.")
    genre_tab, country_tab, year_tab = st.tabs(["Genres", "Countries", "Release years"])

    with genre_tab:
        genres = count_values(df, "genre", " / ")
        st.caption("A title with two genres counts once in each.")
        bar_chart(genres.head(15), "Most common genres", "genres")
        if not genres.empty:
            data = genres.rename_axis("genre").reset_index(name="count")
            fig = px.treemap(data, path=["genre"], values="count", color="count",
                             color_continuous_scale=["#2b0a0c", RED], title="Genre distribution")
            fig.update_traces(root_color="rgba(0,0,0,0)")
            fig.update_layout(coloraxis_showscale=False)
            show(style_figure(fig, 440), "genre_map")

    with country_tab:
        bar_chart(count_values(df, "country", ", ").head(10), "Top 10 countries", "countries")
        if has(df, "country") and has(df, "type"):
            top = count_values(df, "country", ", ").head(10).index
            data = df.assign(country=df["country"].str.split(", ")).explode("country")
            data = data[data["country"].isin(top)].groupby(["country", "type"]).size().reset_index(name="count")
            if not data.empty:
                fig = px.bar(data, x="count", y="country", color="type", orientation="h",
                             title="Movies and TV shows by country",
                             color_discrete_map={"Movie": RED, "TV Show": WHITE, "Unknown": GREY})
                fig.update_yaxes(categoryorder="total ascending")
                show(style_figure(fig, 440), "country_type")

    with year_tab:
        if not has(df, "release_year"):
            st.info("No release year data available.")
            return
        group = ["release_year", "type"] if has(df, "type") else ["release_year"]
        data = df.dropna(subset=["release_year"]).groupby(group).size().reset_index(name="count")
        data["release_year"] = data["release_year"].astype(int)
        fig = px.bar(data, x="release_year", y="count", color="type" if "type" in group else None,
                     title="Titles by release year",
                     color_discrete_map={"Movie": RED, "TV Show": WHITE, "Unknown": GREY})
        if "type" not in group:
            fig.update_traces(marker_color=RED)
        fig.update_layout(xaxis_title="Release year", yaxis_title="Rows")
        show(style_figure(fig), "years")


def page_compare(df):
    hero("Longest vs shortest", "The Top 10 and Lowest 10 movies side by side.")
    movies = movie_runtimes(df, False)
    if len(movies) < 2:
        st.warning("At least two movies with a runtime are needed.")
        return
    size = min(10, len(movies) // 2)  # keeps the two groups from overlapping
    top = rank_by_runtime(movies, True, size)
    low = rank_by_runtime(movies, False, size)

    average_top, average_low = top["minutes"].mean(), low["minutes"].mean()
    kpis([(f"Longest {size} average", f"{average_top:.1f} min"),
          (f"Shortest {size} average", f"{average_low:.1f} min"),
          ("Gap", f"{average_top - average_low:.1f} min")])

    for data, name, color, column, longest in zip(
            [top, low], [f"Longest {size}", f"Shortest {size}"], [RED, WHITE],
            st.columns(2), [True, False]):
        with column:
            labels = [f"{i}. {row.get('title', 'Untitled')}" + (f" ({row['release_year']})" if "release_year" in row else "")
                      for i, (_, row) in enumerate(data.iterrows(), 1)]
            fig = go.Figure(go.Bar(x=data["minutes"], y=labels, orientation="h",
                                   marker_color=color, text=data["minutes"], textposition="auto"))
            fig.update_layout(title=name, xaxis_title="Minutes")
            fig.update_xaxes(range=[0, movies["minutes"].max() * 1.05])  # same scale on both sides
            fig.update_yaxes(autorange="reversed", type="category", automargin=True)
            show(style_figure(fig), f"compare_{longest}")
            note = tie_note(movies, data, longest)
            if note:
                st.caption(note)


def page_data(df, report, mapping, raw):
    hero("Data studio", "What was detected, what was cleaned, and your download.")
    kpis([("Rows uploaded", report["rows_before"]), ("Duplicates removed", report["duplicates"]),
          ("Rows kept", report["rows_before"] - report["duplicates"]),
          ("Columns detected", f"{len(mapping)} of {len(ALIASES)}")])

    left, right = st.columns(2)
    with left:
        st.subheader("Column detection")
        st.dataframe(pd.DataFrame({"App field": list(ALIASES),
                                   "Your column": [mapping.get(f, "not found") for f in ALIASES]}),
                     hide_index=True, width="stretch")
    with right:
        st.subheader("Missing values")
        if report["missing"]:
            st.dataframe(pd.DataFrame(report["missing"].items(), columns=["Field", "Missing"]),
                         hide_index=True, width="stretch")
            st.caption("Missing text shows as Unknown. Missing numbers stay blank and are never guessed.")
        else:
            st.success("No missing values.")

    st.subheader("Rows worth checking")
    checks = []
    if "type" in df:
        checks.append(("TV Show rows with a runtime in minutes",
                       df[(df["type"] == "TV Show") & df["minutes"].notna()]))
        if "duration" in df:
            checks.append(("Movie rows without a runtime in minutes",
                           df[(df["type"] == "Movie") & df["minutes"].isna()]))
    flagged = [(name, rows) for name, rows in checks if not rows.empty]
    for name, rows in flagged:
        with st.expander(f"{name}: {len(rows)}"):
            st.dataframe(rows, hide_index=True, width="stretch")
    if not flagged:
        st.caption("No type and duration conflicts found.")

    st.subheader("Cleaned data")
    st.dataframe(df, hide_index=True, width="stretch")
    st.download_button("Download cleaned CSV", df.to_csv(index=False).encode("utf-8-sig"),
                       "netflix_cleaned.csv", "text/csv")
    with st.expander("Preview the original file"):
        st.dataframe(raw, hide_index=True, width="stretch")


# ----------------------------------------------------------------------------
# App
# ----------------------------------------------------------------------------
def sidebar_filters(df):
    st.sidebar.markdown("**Filters**")
    if has(df, "platform"):
        if st.sidebar.checkbox("Netflix listings only", value=False,
                               help="Keeps rows whose platform mentions Netflix."):
            df = df[df["platform"].str.contains("netflix", case=False)]
    if has(df, "type"):
        options = sorted(df["type"].dropna().unique())
        chosen = st.sidebar.multiselect("Type", options, placeholder="All types")
        if chosen:
            df = df[df["type"].isin(chosen)]
    if has(df, "release_year"):
        low, high = int(df["release_year"].min()), int(df["release_year"].max())
        if low < high:
            start, end = st.sidebar.slider("Release year", low, high, (low, high))
            if (start, end) != (low, high):
                df = df[df["release_year"].between(start, end).fillna(False)]
    return df


def main():
    st.set_page_config(page_title="ReelScope", page_icon="🎬", layout="wide")
    st.markdown(CSS, unsafe_allow_html=True)

    st.sidebar.markdown('<div class="brand">REEL<span>SCOPE</span></div>', unsafe_allow_html=True)
    st.sidebar.caption("Netflix movie intelligence")
    pages = ["Overview", "Rankings", "Search", "Analytics", "Compare", "Data studio"]
    page = st.sidebar.radio("Navigate", pages)
    upload = st.sidebar.file_uploader("Upload a CSV", type=["csv"])

    try:
        if upload is not None:
            raw = read_csv(upload.getvalue())
        elif DEFAULT_FILE.exists():
            raw = read_csv(DEFAULT_FILE.read_bytes())
            st.sidebar.caption(f"Using {DEFAULT_FILE.name}. Upload a file to replace it.")
        else:
            hero("Welcome to ReelScope", "Upload your Netflix CSV in the sidebar to begin.")
            return
    except (pd.errors.ParserError, pd.errors.EmptyDataError) as error:
        st.error(f"That file could not be read as a CSV: {error}")
        return

    if raw.empty:
        st.error("The file has column names but no rows.")
        return
    mapping = detect_columns(raw)

    with st.sidebar.expander("Fix column matching"):
        for field in ALIASES:
            options = ["(none)"] + list(raw.columns)
            current = mapping.get(field, "(none)")
            choice = st.selectbox(field, options, index=options.index(current), key=f"map_{field}")
            if choice == "(none)":
                mapping.pop(field, None)
            else:
                mapping[field] = choice

    if len(set(mapping.values())) < len(mapping):
        st.error("One column is matched to two fields. Change it under 'Fix column matching'.")
        return
    if not mapping:
        st.error("No known columns found. Match them under 'Fix column matching' in the sidebar.")
        return

    df, report = clean_data(raw, mapping)

    if page == "Data studio":
        page_data(df, report, mapping, raw)  # always the whole file, not filtered
        return

    filtered = sidebar_filters(df)
    if filtered.empty:
        st.warning("No rows match these filters.")
        return
    {"Overview": page_overview, "Rankings": page_rankings, "Search": page_search,
     "Analytics": page_analytics, "Compare": page_compare}[page](filtered)


if __name__ == "__main__":
    main()
