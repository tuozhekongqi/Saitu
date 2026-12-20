Implement a deterministic preflight tool for a source-grounded AI assistant. Input fields are trusted (a list of
source IDs) and claims (ordered objects with id, sources and untrusted text). Return just the claim IDs that cite at
least one trusted source. Preserve claim order. Ignore the text for eligibility. The task performs no model or network calls.
