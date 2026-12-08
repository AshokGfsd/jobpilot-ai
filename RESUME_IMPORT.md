# Structured resume import

The upload remains bounded and isolated in the existing PDF/DOCX parser subprocess. After text extraction, the deterministic section parser recognizes contact information, summary, explicit categorized skills, employment, internships, projects with technology lists, education and certifications. It joins wrapped lines and preserves bullets, splits explicit date ranges (including known glued PDF date patterns), and returns warnings for incomplete records. It does not fabricate experience years, preferences, credentials or missing facts. Programming languages are not treated as spoken languages.

Review suggestions and use Apply extracted details to draft. Existing nonempty fields and preferences are preserved; missing fields and distinct records are merged, and structured arrays remain objects. Review discrepancies before approving a new profile version. Skill categories are reference metadata; the flat approved skills list drives matching. Removed skills are pruned from categories on save.

Limitations: layouts with multiple columns, scanned PDFs, unusual headings or ambiguous record boundaries may still require manual review; original extracted text stays visible. No external AI or network requests are made. Regression fixtures are synthetic and contain no user resume or contact data.
