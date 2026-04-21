import json
import os
from typing import Any, Dict

import pandas as pd
from databricks import sql
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from groq import Groq
from pydantic import BaseModel

load_dotenv()

app = FastAPI(title="Telecom KPI GenAI API")

# -----------------------------
# ENV
# -----------------------------
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
DATABRICKS_HOST = os.getenv("DATABRICKS_HOST")
DATABRICKS_HTTP_PATH = os.getenv("DATABRICKS_HTTP_PATH")
DATABRICKS_TOKEN = os.getenv("DATABRICKS_TOKEN")

if not GROQ_API_KEY:
    raise ValueError("Missing GROQ_API_KEY in .env")

if not DATABRICKS_HOST:
    raise ValueError("Missing DATABRICKS_HOST in .env")

if not DATABRICKS_HTTP_PATH:
    raise ValueError("Missing DATABRICKS_HTTP_PATH in .env")

if not DATABRICKS_TOKEN:
    raise ValueError("Missing DATABRICKS_TOKEN in .env")

client = Groq(api_key=GROQ_API_KEY)

# -----------------------------
# REQUEST MODEL
# -----------------------------
class QueryRequest(BaseModel):
    query: str


# -----------------------------
# DB CONNECTION
# -----------------------------
def get_connection():
    return sql.connect(
        server_hostname=DATABRICKS_HOST,
        http_path=DATABRICKS_HTTP_PATH,
        access_token=DATABRICKS_TOKEN,
    )


def run_query(query: str) -> pd.DataFrame:
    print("\nExecuting SQL:\n", query)

    conn = get_connection()
    cursor = conn.cursor()

    try:
        cursor.execute(query)
        rows = cursor.fetchall()
        columns = [col[0] for col in cursor.description]
        return pd.DataFrame(rows, columns=columns)
    finally:
        cursor.close()
        conn.close()


# -----------------------------
# GROQ HELPER
# -----------------------------
def ask_groq(prompt: str, system_prompt: str = "You are a telecom KPI assistant.") -> str:
    response = client.chat.completions.create(
        model="llama-3.3-70b-versatile",
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        temperature=0,
    )
    return response.choices[0].message.content.strip()


# -----------------------------
# AI QUERY ANALYZER
# -----------------------------
def analyze_user_query(user_query: str) -> Dict[str, Any]:
    prompt = f"""
Convert this telecom KPI query into JSON.

Allowed intents:
- worst_sites
- best_sites
- sla_summary
- worst_clusters
- best_clusters
- worst_sites_penalty_amount
- worst_clusters_penalty_amount

Rules:
- Return ONLY JSON
- No explanation text
- If cluster is missing, return null
- If month is missing, use "2025-01-01"
- Convert month like Jan-26 to YYYY-MM-DD using first day of month
- If limit is missing, use 5
- If user asks "worst 3 clusters", use intent "worst_clusters"
- If user asks "best 5 clusters", use intent "best_clusters"
- If user asks "worst sites by penalty amount", use intent "worst_sites_penalty_amount"
- If user asks "worst clusters by penalty amount", use intent "worst_clusters_penalty_amount"
- If query contains words like "compare", "difference","vs","between",return intent "compare_clusters"

Example 1:
{{
  "intent": "worst_sites",
  "cluster": "PUNE-2",
  "month": "2026-01-01",
  "limit": 5
}}

Example 2:
{{
  "intent": "worst_clusters",
  "cluster": null,
  "month": "2026-01-01",
  "limit": 3
}}

Example 3:
{{
  "intent": "worst_sites_penalty_amount",
  "cluster": "PUNE-2",
  "month": "2026-01-01",
  "limit": 5
}}

Example 4:
{{
  "intent": "worst_clusters_penalty_amount",
  "cluster": null,
  "month": "2026-01-01",
  "limit": 3
}}

Example 5:
{{
  "intent": "compare_clusters",
  "cluster": ["NAGPUR", "AKOLA"],
  "month": "2026-01-01",
  "limit": null
}}

User query:
{user_query}
"""

    result = ask_groq(
        prompt,
        system_prompt="You are a telecom KPI parser. Return only valid JSON."
    ).strip()

    try:
        if result.startswith("```json"):
            result = result.replace("```json", "").replace("```", "").strip()
        elif result.startswith("```"):
            result = result.replace("```", "").strip()

        parsed = json.loads(result)

        if isinstance(parsed, str):
            parsed = json.loads(parsed)

        return parsed

    except Exception:
        return {"error": "Invalid JSON from LLM", "raw": result}


# -----------------------------
# SQL BUILDER
# -----------------------------
def build_sql(parsed: Dict[str, Any]) -> str:
    intent = parsed.get("intent")
    cluster = parsed.get("cluster")
    month = parsed.get("month", "2025-01-01")
    limit = int(parsed.get("limit", 5))
    
    if intent == "compare_clusters":
        raise ValueError("compare intent not supported yet")

    cluster_filter = ""
    if cluster:
        cluster_filter = f"AND upper(cluster) = upper('{cluster}')"

    if intent == "worst_sites":
        return f"""
        SELECT
            site_key,
            cluster,
            month,
            penalty_mins,
            penalty_amount,
            operational_uptime,
            sla_status
        FROM telecom_ai.kpi_rag.site_month_kpi
        WHERE month = DATE('{month}')
        {cluster_filter}
        ORDER BY penalty_mins DESC
        LIMIT {limit}
        """

    elif intent == "best_sites":
        return f"""
        SELECT
            site_key,
            cluster,
            month,
            penalty_mins,
            penalty_amount,
            operational_uptime,
            sla_status
        FROM telecom_ai.kpi_rag.site_month_kpi
        WHERE month = DATE('{month}')
        {cluster_filter}
        ORDER BY operational_uptime DESC
        LIMIT {limit}
        """

    elif intent == "sla_summary":
        return f"""
        SELECT
            cluster,
            month,
            total_sites,
            breached_sites,
            met_sites,
            sla_percent
        FROM telecom_ai.kpi_rag.cluster_sla_summary
        WHERE month = DATE('{month}')
        {cluster_filter}
        ORDER BY sla_percent ASC
        LIMIT {limit}
        """

    elif intent == "worst_clusters":
        return f"""
        SELECT
            cluster,
            month,
            COUNT(*) AS total_sites,
            SUM(penalty_mins) AS total_penalty_mins,
            ROUND(AVG(operational_uptime), 3) AS avg_uptime
        FROM telecom_ai.kpi_rag.site_month_kpi
        WHERE month = DATE('{month}')
        GROUP BY cluster, month
        ORDER BY total_penalty_mins DESC
        LIMIT {limit}
        """

    elif intent == "best_clusters":
        return f"""
        SELECT
            cluster,
            month,
            COUNT(*) AS total_sites,
            SUM(penalty_mins) AS total_penalty_mins,
            ROUND(AVG(operational_uptime), 3) AS avg_uptime
        FROM telecom_ai.kpi_rag.site_month_kpi
        WHERE month = DATE('{month}')
        GROUP BY cluster, month
        ORDER BY avg_uptime DESC
        LIMIT {limit}
        """

    elif intent == "worst_sites_penalty_amount":
        return f"""
        SELECT
            site_key,
            cluster,
            month,
            penalty_mins,
            penalty_amount,
            operational_uptime,
            sla_status
        FROM telecom_ai.kpi_rag.site_month_kpi
        WHERE month = DATE('{month}')
        {cluster_filter}
        ORDER BY penalty_amount DESC
        LIMIT {limit}
        """

    elif intent == "worst_clusters_penalty_amount":
        return f"""
        SELECT
            cluster,
            month,
            COUNT(*) AS total_sites,
            SUM(penalty_amount) AS total_penalty_amount,
            SUM(penalty_mins) AS total_penalty_mins,
            ROUND(AVG(operational_uptime), 3) AS avg_uptime
        FROM telecom_ai.kpi_rag.site_month_kpi
        WHERE month = DATE('{month}')
        GROUP BY cluster, month
        ORDER BY total_penalty_amount DESC
        LIMIT {limit}
        """

    else:
        raise ValueError(f"Unsupported intent: {intent}")
    
    
def handle_comparison(query: str):
    try:
        # simple extraction (basic version)
        query_lower = query.lower()

        clusters = []
        known_clusters = [
            "pune-1", "pune-2", "pune-3",
            "nagpur", "akola", "nashik",
            "kolhapur", "solapur", "latur",
            "ahilyanagar"
        ]

        for c in known_clusters:
            if c in query_lower:
                clusters.append(c.upper())

        if len(clusters) < 2:
            return {
                "data": [],
                "explanation": "Please mention at least 2 clusters to compare."
            }

        cluster_list = "', '".join(clusters)

        sql_query = f"""
        SELECT 
            cluster,
            AVG(operational_uptime) as avg_uptime,
            SUM(penalty_amount) as total_penalty
        FROM telecom_ai.kpi_rag.site_month_kpi
        WHERE cluster IN ('{cluster_list}')
        GROUP BY cluster
        ORDER BY avg_uptime DESC
        """

        df = run_query(sql_query)

        explanation = f"Comparison between {', '.join(clusters)} based on uptime and penalty."

        return {
            "query": query,
            "sql": sql_query,
            "data": df.to_dict(orient="records"),
            "explanation": explanation
        }

    except Exception as e:
        return {
            "data": [],
            "explanation": f"Error in comparison: {str(e)}"
        }

def classify_route(user_query: str) -> dict:
    prompt = f"""
Classify this telecom query into exactly one route.

Allowed routes:
- kpi_query
- penalty_query
- sla_query
- uptime_query

Rules:
- Return ONLY JSON
- Use this format:
{{"route": "kpi_query"}}

Examples:
Query: show worst sites in pune-2
Output: {{"route": "kpi_query"}}

Query: show worst sites by penalty amount in pune-2
Output: {{"route": "penalty_query"}}

Query: show sla summary for jan-26
Output: {{"route": "sla_query"}}

Query: compare uptime of pune-2 vs nagpur
Output: {{"route": "uptime_query"}}

User query:
{user_query}
"""

    result = ask_groq(
        prompt,
        system_prompt="You are a telecom router. Return only valid JSON."
    ).strip()

    if result.startswith("```json"):
        result = result.replace("```json", "").replace("```", "").strip()
    elif result.startswith("```"):
        result = result.replace("```", "").strip()

    parsed = json.loads(result)

    if isinstance(parsed, str):
        parsed = json.loads(parsed)

    return parsed

# -----------------------------
# EXPLANATION
# -----------------------------
def explain_result(user_query: str, df: pd.DataFrame) -> str:
    if df.empty:
        return "No data found for this query."

    sample = df.head(5).to_dict(orient="records")

    prompt = f"""
User asked:
{user_query}

Result sample:
{sample}

Explain in simple telecom language.
Keep it short.
Mention:
1. key finding
2. worst or best performer
3. business impact
"""

    return ask_groq(prompt, system_prompt="You are a telecom KPI analyst.")


# -----------------------------
# ROUTES
# -----------------------------
@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/test-db")
def test_db():
    try:
        df = run_query("SELECT 1 AS test_col")
        return {"data": df.to_dict(orient="records")}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/analyze")
def analyze(req: QueryRequest):
    try:
        return analyze_user_query(req.query)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    
@app.post("/route")
def route_query(req: QueryRequest):
    try:
        return classify_route(req.query)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.post("/chat")
def chat(req: QueryRequest):
    try:
        user_query = req.query.lower()

        # 🔥 STEP 1: ROUTER (decision layer)
        if "compare" in user_query or "vs" in user_query:
            return handle_comparison(req.query)

        # 🔥 STEP 2: NORMAL FLOW
        parsed = analyze_user_query(req.query)

        if "error" in parsed:
            return {
                "query": req.query,
                "data": [],
                "explanation": "I could not understand the query. Try /help."
            }

        try:
            sql_query = build_sql(parsed)
        except ValueError:
            return {
                "query": req.query,
                "data": [],
                "explanation": "This type of query is not supported yet."
            }

        df = run_query(sql_query)
        explanation = explain_result(req.query, df)

        return {
            "query": req.query,
            "parsed": parsed,
            "sql": sql_query,
            "data": df.to_dict(orient="records"),
            "explanation": explanation
        }

    except Exception as e:
        return {
            "query": req.query,
            "data": [],
            "explanation": f"System error: {str(e)}"
        }