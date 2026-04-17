"""
Tool: search_kb — searches the Knowledge Base using SQLite FTS5.
Returns relevant runbook articles for a given query.
"""

import json
from typing import Optional
from backend.db.database import get_connection


def search_kb(query: str, issue_type: Optional[str] = None, top_k: int = 3) -> dict:
    """
    Search the IT knowledge base for articles relevant to the query.

    Args:
        query: Natural language search query (e.g., "okta account locked out")
        issue_type: Optional filter - "account_login", "vpn_network", or "access_permission"
        top_k: Number of top results to return (default 3)

    Returns:
        dict with 'articles' list, each having article_id, title, category,
        relevant_excerpt (first 600 chars), and match_score.
    """
    conn = get_connection()
    try:
        cur = conn.cursor()

        # Category filter mapping
        category_filters = {
            "account_login": "Account",
            "vpn_network": "Network",
            "access_permission": "Access",
        }

        category_like = None
        if issue_type and issue_type in category_filters:
            category_like = f"%{category_filters[issue_type]}%"

        # FTS5 search
        if category_like:
            cur.execute("""
                SELECT kb.article_id, kb.title, kb.category, kb.content,
                       rank AS match_score
                FROM kb_fts
                JOIN knowledge_base kb ON kb.article_id = kb_fts.article_id
                WHERE kb_fts MATCH ? AND kb.category LIKE ?
                ORDER BY rank
                LIMIT ?
            """, (query, category_like, top_k))
        else:
            cur.execute("""
                SELECT kb.article_id, kb.title, kb.category, kb.content,
                       rank AS match_score
                FROM kb_fts
                JOIN knowledge_base kb ON kb.article_id = kb_fts.article_id
                WHERE kb_fts MATCH ?
                ORDER BY rank
                LIMIT ?
            """, (query, top_k))

        rows = cur.fetchall()

        if not rows:
            # Fallback: LIKE search on content
            like_query = f"%{query[:50]}%"
            cur.execute("""
                SELECT article_id, title, category, content, 0 AS match_score
                FROM knowledge_base
                WHERE content LIKE ? OR title LIKE ?
                LIMIT ?
            """, (like_query, like_query, top_k))
            rows = cur.fetchall()

        articles = []
        for row in rows:
            content = row["content"]
            # Extract relevant excerpt (resolution steps section if present)
            excerpt = _extract_relevant_section(content, query)
            articles.append({
                "article_id": row["article_id"],
                "title": row["title"],
                "category": row["category"],
                "relevant_excerpt": excerpt,
                "full_content": content,
                "match_score": row["match_score"],
            })

        return {
            "query": query,
            "articles_found": len(articles),
            "articles": articles,
            "source": "knowledge_base",
        }

    except Exception as e:
        return {
            "query": query,
            "articles_found": 0,
            "articles": [],
            "error": str(e),
            "source": "knowledge_base",
        }
    finally:
        conn.close()


def _extract_relevant_section(content: str, query: str) -> str:
    """Extract the most relevant section of an article."""
    lines = content.split("\n")
    # Try to find and return the resolution steps section
    in_section = False
    section_lines = []
    for line in lines:
        if any(kw in line.lower() for kw in ["## resolution", "## diagnostic", "## symptoms", "## possible causes"]):
            in_section = True
            section_lines = [line]
        elif line.startswith("## ") and in_section:
            break
        elif in_section:
            section_lines.append(line)

    if section_lines:
        return "\n".join(section_lines[:25])  # First 25 lines of section

    # Fallback: first 600 chars
    return content[:600]
