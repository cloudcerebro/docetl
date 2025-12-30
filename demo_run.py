from ops.pubmed.query_builder import transform as build_queries
from ops.pubmed.search import transform as search_pubmed
from ops.pubmed.fetch import transform as fetch_abstracts
from ops.extract.screen import transform as screen_documents
from ops.extract.llm_extract import transform as extract_fields
from ops.report.render_markdown import transform as render_report
from ops.notify.send_email import transform as send_email

config = {
    "topics": [
        {
            "name": "telemedicine heart failure",
            "include": ["telemedicine", "heart failure"],
            "exclude": ["editorial", "animal", "pediatric"],
            "start_year": 2022,
            "max_results": 3
        }
    ]
}

print("▶ Building queries...")
queries = build_queries(config)

print("▶ Searching PubMed...")
search_results = search_pubmed(queries)

print("▶ Fetching abstracts...")
documents = fetch_abstracts(search_results)

print("▶ Screening papers...")
screened = screen_documents(documents)
included = [s for s in screened if s["include"]]
print(f"✓ {len(included)} paper(s) passed screening")

print("▶ Extracting structured fields with AI...")
extractions = extract_fields(screened)

print("▶ Rendering Markdown report...")
report = render_report(extractions)

print("\n===== REPORT PREVIEW =====\n")
print(report[:1500])

print("\n▶ Sending email...")
result = send_email(
    report,
    recipients=["rintheya13@gmail.com"],
    subject="Demo – Automated Literature Review"
)

print("✓  Email result:", result)
