def _wrap(term: str) -> str:
    term = term.strip()
    return f"({term}[Title/Abstract])"


def build_include_block(terms):
    if not terms:
        return ""
    return " AND ".join(_wrap(t) for t in terms)


def build_exclude_block(terms):
    if not terms:
        return ""
    return " NOT (" + " OR ".join(_wrap(t) for t in terms) + ")"


def build_filter_block(filters):
    blocks = []
    if filters.get("year_from"):
        blocks.append(f'("{filters["year_from"]}"[DP] : "3000"[DP])')
    if filters.get("language") == "english":
        blocks.append("(english[Language])")
    if filters.get("humans_only"):
        blocks.append("(humans[MeSH Terms])")
    return " AND ".join(blocks)


def transform(config: dict):
    queries = []
    filters = config.get("filters", {})
    max_results = config.get("max_results_per_topic", 50)

    for topic in config.get("topics", []):
        topic_name = topic["name"]
        include_terms = [topic_name] + topic.get("include", [])
        exclude_terms = topic.get("exclude", [])

        include_block = build_include_block(include_terms)
        exclude_block = build_exclude_block(exclude_terms)
        filter_block = build_filter_block(filters)

        parts = [include_block]
        if exclude_block:
            parts.append(exclude_block)
        if filter_block:
            parts.append(filter_block)

        queries.append({
            "topic": topic_name,
            "query": " AND ".join(parts),
            "filters": filters,
            "max_results": max_results
        })

    return queries
