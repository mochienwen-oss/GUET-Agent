# Synthetic local campus answer catalog

`campus_catalog.synthetic.json` contains invented school wording. Use it only for offline
testing and demos labeled synthetic. Do not use it as the configured catalog for normal use.

The local operator sets an absolute path to a separately reviewed UTF-8 JSON snapshot.
Publish updates by atomic rename, not by editing the live file. The app never edits the
snapshot, imports existing Web databases/indexes, or treats a missing snapshot as empty.
A snapshot has exactly `{"schema_version":1,"documents":[...]}` at the top level.

Every eligible document must explicitly specify `publication:"published"`,
`audience:"campus_school_student"`, and `visibility:"school"` or `"public"`.
Both visibilities are **only available after school student login** on this endpoint;
`public` is source metadata, not a grant to guests. Exclude personal records, internal
documents, draft materials, and anything without reviewer authorization from the
snapshot before publishing it. A document with absent or nonmatching access labels
is excluded even if it wound up in the snapshot.

Use stable opaque `doc_id` and per-document `chunk_id` values, not filenames, URLs,
secrets, or personal identifiers. Each document provides a title, integer
`document_year` (1900 to 2100) or null, and one or more chunks with a text excerpt
and a heading path. Each curriculum document must also provide an explicit major
and level (`undergraduate` or `graduate`) and can only answer scoped questions.
The digest in the response identifies the approved snapshot projection; it is not a
publication date. The service double-checks the complete snapshot internally before
returning evidence. Max 4 MB, 500 documents, 5,000 approved chunks; at most two excerpts
are returned. The evidence selection function can select IDs but cannot author answer
text; the server builds it from verified excerpts. No model performs external calls.
