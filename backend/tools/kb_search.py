"""
Tool: search_kb — searches the Knowledge Base using SQLite FTS5 plus lexical reranking.
Returns relevant runbook articles for a given query.
"""

from __future__ import annotations

import re
from typing import Optional

from backend.db.database import get_connection
from backend.services.llm_client import chat_completion
import json


STOP_WORDS = {
    "a",
    "an",
    "and",
    "are",
    "can",
    "cant",
    "cannot",
    "do",
    "for",
    "get",
    "got",
    "help",
    "i",
    "im",
    "issue",
    "it",
    "my",
    "not",
    "please",
    "problem",
    "the",
    "to",
    "with",
}

PHRASE_EXPANSIONS = {
    "new phone": ["new device", "replaced phone"],
    "mfa push": ["okta verify push", "push notification"],
    "okta verify": ["mfa", "authenticator"],
    "password reset": ["reset password"],
    "re enroll": ["reenroll", "reenrollment", "enroll", "reset"],
}

TERM_EXPANSIONS = {
    "device": ["phone"],
    "factor": ["mfa"],
    "mfa": ["verify", "factor", "authenticator"],
    "phone": ["device"],
    "push": ["notification", "verify"],
    "reenroll": ["reenrollment", "enroll", "reset"],
    "reset": ["reenroll"],
    "totp": ["code", "authenticator"],
    "verify": ["mfa", "authenticator"],
}

def _generate_llm_search_terms(query: str) -> dict[str, list[str]]:
    """
    Use an LLM to extract keywords, synonyms, and sub-queries from a natural language query.
    """
    system_prompt = """
    You are an expert IT support search optimizer.
    Given a user's IT problem query, extract and expand it into a set of search terms.
    Return a JSON object with:
    - keywords: A list of core technical terms (e.g., "Okta", "VPN", "MFA").
    - synonyms: Related terms for the core concepts (e.g., "lockout" -> "locked", "disabled").
    - phrases: Specific troubleshooting phrases or error messages.
    
    Example:
    Query: "My Okta account is locked out and I can't login"
    Result: {
      "keywords": ["Okta", "account", "login"],
      "synonyms": ["locked", "lockout", "disabled", "access"],
      "phrases": ["Okta account lockedout", "cannot login to okta", "reset okta account"]
    }
    """
    
    try:
        response_text = chat_completion([
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": f"Query: \"{query}\""}
        ], response_format={"type": "json_object"})
        
        data = json.loads(response_text)
        return {
            "keywords": data.get("keywords", []),
            "synonyms": data.get("synonyms", []),
            "phrases": data.get("phrases", [])
        }
    except Exception as e:
        print(f"[TOOL: search_kb] LLM keyword extraction failed: {e}")
        return {"keywords": [], "synonyms": [], "phrases": []}


ISSUE_TYPE_HINTS = {
    "account_login": ["account / login", "mfa", "okta", "password"],
    "vpn_network": ["network / vpn", "vpn", "network"],
    "access_permission": ["access / permissions", "access", "permission", "policy"],
}


def _normalize_text(text: str) -> str:
    normalized = (text or "").lower()
    normalized = re.sub(r"re[\s\-_/]*enroll(?:ment)?", " reenroll ", normalized)
    normalized = re.sub(r"okta[\s\-_/]*verify", " okta verify ", normalized)
    normalized = re.sub(r"push notification", " push notification ", normalized)
    normalized = re.sub(r"[^a-z0-9]+", " ", normalized)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    return normalized


def _tokenize_query(text: str) -> list[str]:
    tokens = []
    for token in _normalize_text(text).split():
        if len(token) < 2 or token in STOP_WORDS:
            continue
        if token not in tokens:
            tokens.append(token)
    return tokens


def _extract_phrases(text: str) -> list[str]:
    normalized = _normalize_text(text)
    return [phrase for phrase in PHRASE_EXPANSIONS if phrase in normalized]


def _expand_terms(tokens: list[str], phrases: list[str]) -> list[str]:
    expanded = list(tokens)
    for phrase in phrases:
        for term in _tokenize_query(phrase):
            if term not in expanded:
                expanded.append(term)
        for expansion in PHRASE_EXPANSIONS[phrase]:
            for term in _tokenize_query(expansion):
                if term not in expanded:
                    expanded.append(term)

    for token in list(expanded):
        for synonym in TERM_EXPANSIONS.get(token, []):
            for term in _tokenize_query(synonym):
                if term not in expanded:
                    expanded.append(term)

    return expanded


def _build_fts_query(terms: list[str], operator: str = "OR") -> str:
    safe_terms = [f'"{term}"' for term in terms if term]
    if not safe_terms:
        return ""
    return f" {operator} ".join(safe_terms)


def _is_issue_type_match(issue_type: Optional[str], category: str, text: str) -> bool:
    if not issue_type:
        return True
    hints = ISSUE_TYPE_HINTS.get(issue_type, [])
    haystack = f"{_normalize_text(category)} {_normalize_text(text)}"
    return any(_normalize_text(hint) in haystack for hint in hints)


def _issue_type_bonus(issue_type: Optional[str], category: str, text: str) -> float:
    if not issue_type:
        return 0.0
    hints = ISSUE_TYPE_HINTS.get(issue_type, [])
    haystack = f"{_normalize_text(category)} {_normalize_text(text)}"
    return 6.0 if any(_normalize_text(hint) in haystack for hint in hints) else 0.0


def _find_excerpt(content: str, preferred_terms: list[str]) -> str:
    lines = [line.strip() for line in content.splitlines() if line.strip()]
    best_line = ""
    best_score = 0.0

    for line in lines:
        if line.startswith("#"):
            continue
        normalized_line = _normalize_text(line)
        if not normalized_line:
            continue

        score = 0.0
        for term in preferred_terms:
            if term in normalized_line.split():
                score += 3.0
            elif term in normalized_line:
                score += 1.0

        if score > best_score:
            best_score = score
            best_line = line

    if not best_line:
        for line in lines:
            if line.startswith("- "):
                best_line = line
                break

    excerpt = best_line or content.strip().splitlines()[0]
    excerpt = re.sub(r"^[\-\*\d\.\)\s]+", "", excerpt).strip()
    return excerpt[:240]


def _score_article(
    *,
    issue_type: Optional[str],
    article: dict,
    core_terms: list[str],
    expanded_terms: list[str],
    phrases: list[str],
    fts_bonus: float,
) -> tuple[float, list[str]]:
    normalized_title = _normalize_text(article["title"])
    normalized_category = _normalize_text(article["category"])
    normalized_content = _normalize_text(article["content"])

    title_tokens = set(normalized_title.split())
    category_tokens = set(normalized_category.split())
    content_tokens = set(normalized_content.split())

    score = 0.0
    matched_terms: list[str] = []
    matched_core_terms = 0

    for term in core_terms:
        if term in title_tokens:
            score += 8.0
            matched_terms.append(term)
            matched_core_terms += 1
        elif term in category_tokens:
            score += 5.0
            matched_terms.append(term)
            matched_core_terms += 1
        elif term in content_tokens:
            score += 3.0
            matched_terms.append(term)
            matched_core_terms += 1

    for term in expanded_terms:
        if term in matched_terms:
            continue
        if term in title_tokens:
            score += 4.0
            matched_terms.append(term)
        elif term in category_tokens:
            score += 2.5
            matched_terms.append(term)
        elif term in content_tokens:
            score += 1.25
            matched_terms.append(term)

    for phrase in phrases:
        normalized_phrase = _normalize_text(phrase)
        if normalized_phrase and normalized_phrase in normalized_title:
            score += 6.0
        elif normalized_phrase and normalized_phrase in normalized_content:
            score += 3.0

    if core_terms:
        score += (matched_core_terms / len(core_terms)) * 10.0

    score += fts_bonus
    score += _issue_type_bonus(
        issue_type=issue_type,
        category=article["category"],
        text=f"{article['title']} {article['content']}",
    )

    return score, matched_terms


def search_kb(query: str, issue_type: Optional[str] = None, top_k: int = 3) -> dict:
    """
    Search the IT knowledge base for articles relevant to the query.

    Args:
        query: Natural language search query (e.g., "okta account locked out")
        issue_type: Optional filter - "account_login", "vpn_network", or "access_permission"
        top_k: Number of top results to return (default 3)

    Returns:
        dict with 'articles' list, each having article_id, title, category,
        content, relevant_excerpt, and match_score.
    """
    import os

    current_cwd = os.getcwd()
    print(f"[TOOL: search_kb] Current location (CWD): {current_cwd}")
    print(f"[TOOL: search_kb] Input: query='{query}', issue_type='{issue_type}', top_k={top_k}")

    # Step 1: LLM-based keyword extraction and expansion
    llm_terms = _generate_llm_search_terms(query)
    llm_keywords = llm_terms.get("keywords", [])
    llm_synonyms = llm_terms.get("synonyms", [])
    llm_phrases = llm_terms.get("phrases", [])
    
    print(f"[TOOL: search_kb] Generated LLM Terms: {llm_terms}")

    normalized_query = _normalize_text(query)
    core_tokens = _tokenize_query(query)
    
    # Merge LLM terms with traditional ones
    combined_keywords = list(set(core_tokens + [_normalize_text(k) for k in llm_keywords if k]))
    combined_synonyms = list(set(_expand_terms(combined_keywords, _extract_phrases(query)) + [_normalize_text(s) for s in llm_synonyms if s]))
    
    phrases = list(set(_extract_phrases(query) + [_normalize_text(p) for p in llm_phrases if p]))

    if not combined_keywords:
        return {
            "query": query,
            "articles_found": 0,
            "articles": [],
            "meta": {
                "normalized_query": normalized_query,
                "keywords": combined_keywords,
                "synonyms": combined_synonyms,
                "phrases": phrases,
                "search_strategy": "empty_query",
                "fallback_used": False,
            },
            "source": "sqlite_kb_hybrid_search",
        }

    conn = get_connection()
    try:
        cur = conn.cursor()
        rows = cur.execute("SELECT article_id, title, category, content FROM knowledge_base").fetchall()
        articles = [dict(row) for row in rows]

        fts_bonus_by_article: dict[str, float] = {}
        search_strategy = "fts_or_lexical_rerank"
        fallback_used = False

        try:
            # Multi-pronged FTS search
            # 1. Search for phrases (highest weight)
            # 2. Search for keywords (medium weight)
            # 3. Search for synonyms (lower weight)
            
            fts_query_phrases = _build_fts_query(phrases, operator="OR")
            fts_query_keywords = _build_fts_query(combined_keywords, operator="OR")
            
            search_query = ""
            if fts_query_phrases and fts_query_keywords:
                search_query = f"({fts_query_phrases}) OR ({fts_query_keywords})"
            elif fts_query_phrases:
                search_query = fts_query_phrases
            else:
                search_query = fts_query_keywords

            if search_query:
                print(f"[TOOL: search_kb] Running LLM-optimized FTS query: {search_query}")
                fts_rows = cur.execute(
                    """
                    SELECT article_id, bm25(kb_fts, 1.0, 10.0, 5.0, 2.0) AS bm25_score
                    FROM kb_fts
                    WHERE kb_fts MATCH ?
                    ORDER BY bm25_score
                    LIMIT 20
                    """,
                    (search_query,),
                ).fetchall()
                for row in fts_rows:
                    bm25_score = float(row["bm25_score"])
                    fts_bonus_by_article[row["article_id"]] = max(0.0, min(15.0, -bm25_score * 4.0))
        except Exception as exc:
            fallback_used = True
            search_strategy = "lexical_only_after_fts_error"
            print(f"[TOOL: search_kb] FTS query failed, falling back to lexical reranking: {exc}")

        scored_articles = []
        for article in articles:
            if not _is_issue_type_match(
                issue_type=issue_type,
                category=article["category"],
                text=f"{article['title']} {article['content']}",
            ):
                continue

            score, matched_terms = _score_article(
                issue_type=issue_type,
                article=article,
                core_terms=combined_keywords,
                expanded_terms=combined_synonyms,
                phrases=phrases,
                fts_bonus=fts_bonus_by_article.get(article["article_id"], 0.0),
            )
            if score <= 0 or not matched_terms:
                continue

            scored_articles.append(
                {
                    "article_id": article["article_id"],
                    "title": article["title"],
                    "category": article["category"],
                    "content": article["content"],
                    "relevant_excerpt": _find_excerpt(article["content"], combined_keywords + combined_synonyms),
                    "match_score": round(score, 2),
                    "matched_terms": matched_terms[:8],
                }
            )

        if not scored_articles:
            fallback_used = True
            search_strategy = "no_match_after_rerank"

        ranked_articles = sorted(
            scored_articles,
            key=lambda article: (article["match_score"], len(article["matched_terms"])),
            reverse=True,
        )[:top_k]

        print(f"[TOOL: search_kb] Found {len(ranked_articles)} relevant articles.")
        for idx, article in enumerate(ranked_articles, start=1):
            print(
                f"  - Article {idx}: {article['title']} "
                f"(Score: {article['match_score']}, Matched: {article['matched_terms']})"
            )

        return {
            "query": query,
            "articles_found": len(ranked_articles),
            "articles": ranked_articles,
            "meta": {
                "normalized_query": normalized_query,
                "keywords": combined_keywords,
                "synonyms": combined_synonyms,
                "phrases": phrases,
                "search_strategy": search_strategy,
                "fallback_used": fallback_used,
            },
            "source": "sqlite_kb_hybrid_search",
        }

    except Exception as exc:
        print(f"[TOOL: search_kb] Error searching KB: {exc}")
        return {
            "query": query,
            "articles_found": 0,
            "articles": [],
            "error": str(exc),
            "meta": {
                "normalized_query": normalized_query,
                "keywords": combined_keywords,
                "synonyms": combined_synonyms,
                "phrases": phrases,
                "search_strategy": "error",
                "fallback_used": True,
            },
            "source": "sqlite_kb_hybrid_search",
        }
    finally:
        conn.close()
