"""
Tool: search_kb — searches the Knowledge Base using SQLite FTS5.
Returns relevant runbook articles for a given query.
"""

import json
import os
import subprocess
from typing import Optional

def search_kb(query: str, issue_type: Optional[str] = None, top_k: int = 3) -> dict:
    """
    Search the IT knowledge base for articles relevant to the query using grep.
    
    Args:
        query: Natural language search query (e.g., "okta account locked out")
        issue_type: Optional filter - "account_login", "vpn_network", or "access_permission"
        top_k: Number of top results to return (default 3)

    Returns:
        dict with 'articles' list, each having article_id, title, category,
        relevant_excerpt, and match_score.
    """
    current_cwd = os.getcwd()
    kb_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "../../data/knowledge_base"))
    
    print(f"[TOOL: search_kb] Current location (CWD): {current_cwd}")
    print(f"[TOOL: search_kb] Input: query='{query}', issue_type='{issue_type}', top_k={top_k}")
    
    try:
        cmd = ["grep", "-rn", "-i", query, kb_dir]
        print(f"[TOOL: search_kb] Running command: {' '.join(cmd)}")
        result = subprocess.run(cmd, capture_output=True, text=True)
        
        matches = {}
        for line in result.stdout.splitlines():
            parts = line.split(":", 2)
            if len(parts) >= 3:
                filepath, line_num = parts[0], parts[1]
                content = ":".join(parts[2:])
                filename = os.path.basename(filepath)
                if filename not in matches:
                    title = filename.replace(".md", "").replace("_", " ").title()
                    matches[filename] = {
                        "article_id": filename.replace(".md", ""),
                        "title": title,
                        "category": issue_type or "Documentation",
                        "relevant_excerpt": "",
                        "match_score": 0,
                    }
                matches[filename]["match_score"] += 1
                # Append excerpt up to 200 chars per matched line
                matches[filename]["relevant_excerpt"] += f"Line {line_num}: {content[:200]}\n"
        
        # Filter by issue_type heuristics
        if issue_type:
            issue_words = [w.lower() for w in issue_type.split("_")]
            filtered_matches = {}
            for k, v in matches.items():
                if any(w in k.lower() for w in issue_words):
                    filtered_matches[k] = v
            # If nothing matches the filter, just return all matches
            if filtered_matches:
                matches = filtered_matches

        articles = sorted(matches.values(), key=lambda x: x["match_score"], reverse=True)[:top_k]

        return {
            "query": query,
            "articles_found": len(articles),
            "articles": articles,
            "source": "grep_knowledge_base",
        }

    except Exception as e:
        print(f"[TOOL: search_kb] Error executing grep: {e}")
        return {
            "query": query,
            "articles_found": 0,
            "articles": [],
            "error": str(e),
            "source": "grep_knowledge_base",
        }
