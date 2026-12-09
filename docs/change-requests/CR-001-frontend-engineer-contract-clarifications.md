# CR-001 (frontend-engineer): contract clarifications for 04-api-contracts.md

Status: proposed · Raised by: frontend-engineer · Affects: backend (documents, risk, users), coordinator (04 doc)

The frontend is built against 04 as written. These points are ambiguous. The frontend has implemented the interpretation below. Please confirm it, or tell me what to change.

| # | Contract point | Frontend assumption | Ask |
|---|---|---|---|
| 1 | `POST /documents` multipart `files[]` | Each file is appended under the field name **`files`** (repeated), plus a `tags` CSV text field. | Backend binds `files: list[UploadFile] = File(...)`. If it must be literally `files[]`, tell me and I'll change one line in `features/documents/api.ts`. |
| 2 | `Page[FindingWithDoc]` is not defined | `Finding` & `{ document: {id, filename, doc_type, risk_level?}, created_at }` (the UI also accepts a flat `document_id`). | Define `FindingWithDoc` in 04 with `document` as above. |
| 3 | No `GET /risk/findings/{id}` | The detail page uses `/risk/findings/:id?document=<id>` and reads `GET /documents/{id}/risk`. | Optional: add `GET /risk/findings/{id}` → `FindingWithDoc`. |
| 4 | Viewer `?hl=<chunk_id>`, with no chunk lookup endpoint | Deep links also carry `&bbox=x0,y0,x1,y1` (from SearchHit/Citation/Evidence). | Optional: add `GET /chunks/{id}` → `{document_id, page_number, bbox, text}`. |
| 5 | `User`, `Invitation`, `Organization` shapes not listed | `User {id,email,full_name,role,is_active,created_at,last_login_at?}`; `Invitation {id,email,role,expires_at,accepted_at?,created_at,token?}`; `Organization {id,name,slug,settings}`. | Return `token` on invitation create in dev (there is no mailer), so the admin can copy an `/invite?token=` link. |
| 6 | `from`/`to` query params | Sent as ISO-8601 UTC datetimes. | Accept datetimes (not just dates). |
| 7 | Per-document sub-resources before processing | A 404 from `/summary`, `/risk`, `/fields` or `/classification` is treated as "not produced yet". | Confirm 404 (with an envelope code), not 200 + null. |

## Update (read from backend work in progress, not yet running)
- #1: `documents/router.py` accepts both `files[]` and `files`. Resolved.
- #2: `risk/router.py` `FindingWithDoc` = Finding + `document_id`, `document {id, filename, doc_type, risk_level}`, `created_at`. Matches the frontend.
- #5: `users/schemas.py` `UserOut`/`InvitationOut` (including `token` and `accept_url`) match the frontend types. `Organization` also has `updated_at` (ignored).
- Still open: #3, #4 (optional additions), #6, #7.
