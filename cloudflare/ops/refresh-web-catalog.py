"""Refresh public documentation paths, without ingesting web content."""
import json
import re
from pathlib import Path
from urllib.request import urlopen
import argparse

LOCAL = None
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
AIRFLOW = "https://airflow.apache.org/docs/apache-airflow/stable/"
DBT = "https://docs.getdbt.com"
DUCKDB = "https://duckdb.org"

def read(url):
    if LOCAL:
        name = {AIRFLOW + "searchindex.js": "dylxn-airflow-index.js", DBT + "/sitemap.xml": "dylxn-docs.getdbt.com.xml", DUCKDB + "/sitemap.xml": "dylxn-duckdb.org.xml"}[url]
        with (LOCAL / name).open("rb") as response:
            content = response.read(2_000_001)
    else:
        with urlopen(url, timeout=20) as response:
            content = response.read(2_000_001)
    if len(content) > 2_000_000:
        raise ValueError("Catalog too large")
    return content.decode()

def urls(url):
    return [node.text for node in ET.fromstring(read(url)).findall(".//{*}loc") if node.text]

def main():
    index = json.loads(re.fullmatch(r"Search\.setIndex\((.*)\)", read(AIRFLOW + "searchindex.js").strip(), re.S).group(1))
    entries = [
        (AIRFLOW + doc + ".html", title)
        for doc, title in zip(index["docnames"], index["titles"], strict=True)
        if re.fullmatch(r"[a-z0-9][a-zA-Z0-9_/-]+", doc) and not doc.startswith(("release_notes", "migrations-ref"))
    ]
    entries.extend((url, "") for url in urls(DBT + "/sitemap.xml") if re.fullmatch(
        r"https://docs\.getdbt\.com/(docs/(?:build|deploy|collaborate|mesh)/|reference/)[a-z0-9/_-]+", url))
    # The DuckDB sitemap lists versioned paths. The stable aliases are what users should cite.
    for url in urls(DUCKDB + "/sitemap.xml"):
        match = re.fullmatch(r"https://duckdb\.org/docs/\d+\.\d+/((?:sql|guides|data)/[a-z0-9/_-]+\.html)", url)
        if match:
            entries.append((DUCKDB + "/docs/stable/" + match.group(1), ""))
    entries.append(("https://learn.microsoft.com/en-us/sql/relational-databases/indexes/clustered-and-nonclustered-indexes-described?view=sql-server-ver17",
                    "SQL Server Clustered and Nonclustered Indexes"))
    entries.append(("https://kafka.apache.org/intro/",
                    "Apache Kafka Introduction Main Concepts Broker Producer Consumer Topic Partition Event Offset"))
    if len(set(entries)) < 400:
        raise ValueError("Incomplete public documentation catalog")
    out = ROOT / "src" / "web-catalog.json"
    out.write_text("[\n" + ",\n".join(json.dumps(row, ensure_ascii=False, separators=(",", ":")) for row in sorted(set(entries))) + "\n]\n")
    print(len(set(entries)), "documentation pages")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local-inputs", type=Path, help="Read downloaded catalog files from this directory")
    LOCAL = parser.parse_args().local_inputs
    main()
