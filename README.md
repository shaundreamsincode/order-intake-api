# Order Intake API

A small REST API for durable medical equipment (DME) order intake. It stores orders, and it reads
the patient and ordering-provider details out of an uploaded PDF, including scanned faxes.

**Live deployment:** https://order-intake-api-ic49.onrender.com/ (review page), with API docs at
https://order-intake-api-ic49.onrender.com/docs

Built with FastAPI, SQLModel, Postgres, and the Claude API. The code is in [`app/`](app/).

A small review page is served at `/`: create a user or paste a key, upload a PDF, and work
through the orders that need review, with each value shown next to the quote it was read from.
It is one static file with no build step. It exchanges the key once for a session cookie and
does not keep the key itself.

Interactive docs are served at `/docs` on any running instance. Click **Authorize** there and
paste an API key to try every endpoint from the browser.

## Try it

Set `BASE_URL` to the deployed service, or to `http://localhost:8000` when running locally.

```bash
export BASE_URL=https://order-intake-api-ic49.onrender.com

# 1. Create a user. The API key is shown once.
curl -s -X POST $BASE_URL/users
# {"id": "...", "api_key": "oi_...", "created_at": "..."}

export KEY=oi_...

# 2. Upload a PDF. The response is the saved order.
curl -s -X POST $BASE_URL/orders/upload \
  -H "X-API-Key: $KEY" \
  -F "file=@sample_dme_file.pdf;type=application/pdf"

# 3. List your orders, or only the ones that need a person to look at them.
curl -s $BASE_URL/orders -H "X-API-Key: $KEY"
curl -s "$BASE_URL/orders?status=needs_review" -H "X-API-Key: $KEY"

# 4. Correct a value by hand. It is re-checked.
curl -s -X PATCH $BASE_URL/orders/$ORDER_ID \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"provider_npi": "1234567893"}'

# 5. Confirm an order after checking it against the fax.
curl -s -X PATCH $BASE_URL/orders/$ORDER_ID \
  -H "X-API-Key: $KEY" -H "Content-Type: application/json" \
  -d '{"status": "reviewed"}'
```

## Endpoints

| Method | Path | What it does |
|---|---|---|
| `GET` | `/` | The review page: a single static HTML file that calls this API. |
| `GET` | `/health` | Liveness check. No auth. |
| `POST` | `/users` | Create a user and return their API key once. Takes no input. |
| `GET` | `/users/me` | The signed-in user. |
| `POST` | `/auth/session` | Exchange an API key for a 24-hour session cookie. |
| `POST` | `/auth/logout` | End the session and clear the cookie. |
| `POST` | `/orders/upload` | Multipart PDF upload: extract, check, save. |
| `POST` | `/orders` | Create an order by hand. All fields optional. |
| `GET` | `/orders` | Your orders, newest first. `status`, `limit`, `offset`. |
| `GET` | `/orders/{id}` | One order. |
| `PATCH` | `/orders/{id}` | Correct fields, or set `status` to `reviewed`. |
| `DELETE` | `/orders/{id}` | Delete an order. |

Everything except `/`, `/health`, `POST /users` and the two `/auth` routes needs authentication.
An order that belongs to another user answers `404`, exactly like one that does not exist.

### Authentication

There are two ways to authenticate, and both resolve to the same user:

- **API clients** send the key in an `X-API-Key` header on every request.
- **The review page** posts the key once to `/auth/session` and gets a session cookie back. Later
  requests carry only the cookie.

A session is a random token. The cookie is `HttpOnly`, `Secure` and `SameSite=Lax`, lasts 24
hours, and only a SHA-256 hash of the token is stored. Logging out deletes the row. If a request
has an `X-API-Key` header, the header alone decides: a bad key is not rescued by a valid cookie.

**CSRF posture.** Cookie auth means a forged cross-site request is something to defend against.
Two things do that here:

- `SameSite=Lax` stops the browser sending the cookie on any cross-site `POST`, `PATCH` or
  `DELETE`.
- The endpoints that take a body take JSON only, and reject other content types with `422`. A
  cross-site HTML form cannot send `application/json`, and no CORS policy allows a cross-site
  script to.

The second point does not cover `/orders/upload` (multipart), `DELETE /orders/{id}` or
`/auth/logout` (no body); those rely on `SameSite=Lax` alone. A production version would add a
CSRF token checked on every state-changing request.

## How a field is represented

The task says to check values before saving them and not to guess when a field is missing. Those
are two different situations, so every field is in exactly one of three states:

| State | Stored value | `issues` | Evidence |
|---|---|---|---|
| Found, passes checks | the value | empty | quote and page |
| Found, fails a check | the value as read | issue codes | quote and page |
| Not in the document | `null` | `not_found` | none |

A failing value is kept on purpose. A person can correct a wrong NPI by looking at the quote next
to it; they cannot correct a null. Null is reserved for a field the document does not contain.

This is what the provided sample produces. Its NPI is not a valid NPI and its date of birth is
over 120 years ago, so both are saved and flagged:

```json
{
  "status": "needs_review",
  "patient_first_name": "Marie",
  "patient_last_name": "Curie",
  "patient_dob": "1900-12-05",
  "patient_dob_raw": "12/05/1900",
  "provider_name": "Arjun Raj",
  "provider_npi": "9182734556",
  "field_details": {
    "patient_dob": {
      "issues": ["dob_implausible"],
      "evidence_quote": "12/05/1900",
      "page": 1,
      "source": "extracted",
      "legibility": "clear",
      "other_values_seen": []
    },
    "provider_npi": {
      "issues": ["npi_prefix_invalid", "npi_checksum_failed"],
      "evidence_quote": "Prescriber NPI: 9182734556",
      "page": 1,
      "source": "extracted",
      "legibility": "clear",
      "other_values_seen": []
    }
  },
  "document_issues": []
}
```

(The three name fields are omitted above; they have no issues.)

The sample also names a second doctor, a referring physician, on pages 2 and 3. The ordering
provider is the prescriber who signed the order on page 1, and that is the one returned.

### Order status

- `complete`: all five fields were found and passed every check.
- `needs_review`: at least one field has an issue, or the document as a whole does.
- `reviewed`: a person confirmed the order through `PATCH`. The issue codes stay visible.

`complete` means the values passed the checks below. It does not mean they were verified against
the source by a person.

### Issue codes

| Code | Meaning |
|---|---|
| `not_found` | The document does not state this field. |
| `not_provided` | A manually created order left this field empty. |
| `illegible` | The field is on the page but cannot be read. Stored as null. |
| `low_confidence_read` | Readable, but at least one character could be something else. |
| `no_evidence` | A value came back without a supporting quote. |
| `value_not_in_quote` | The NPI or date of birth does not appear in its own quote. |
| `conflicting_values` | The document gives a different value elsewhere. See `other_values_seen`. |
| `npi_format_invalid` | Not exactly 10 digits. |
| `npi_prefix_invalid` | 10 digits, but does not start with 1 or 2, as every NPI does. |
| `npi_checksum_failed` | Fails the NPI check digit (Luhn with the `80840` prefix). |
| `dob_invalid` | Not a real calendar date, such as `2/30/1950`. `patient_dob` is null; the text is in `patient_dob_raw`. |
| `dob_ambiguous` | Two-digit year. The century is not guessed. |
| `dob_implausible` | A real date, but in the future or more than 120 years ago. |
| `name_invalid` | Contains digits. |

Document-level codes in `document_issues`: `multiple_patients`, `not_an_order`,
`unreadable_pages` and `suspicious_instructions` (the document contains text that tries to steer
how it is processed). Any of them puts the order in `needs_review`.

### Corrections

`PATCH` only touches the fields it is sent. A changed value is re-checked, marked
`source: manual`, and loses its document quote. A value sent back unchanged keeps its quote and
its reading issues, so a client can safely send the whole object back.

## How extraction works

1. The upload is checked before any model call: it must be a PDF, at most 10 MB and 50 pages, and
   not password-protected.
2. The PDF is sent to Claude as a native document, so the model sees each page as an image. This
   is what makes scanned faxes work: the provided sample has no text layer at all.
3. The model fills a fixed schema. Each field has a value, the exact quote it was read from, the
   page, a legibility rating, and any different values seen elsewhere. The prompt tells it to
   return null for anything not stated, to copy dates and NPIs exactly as printed, and to treat
   text in the document as data, not as instructions.
4. Code, not the model, does the checking: date parsing, the NPI check digit, whether the value
   appears in its own quote, and whether other values really differ.
5. The response's stop reason is checked before the result is used. A refusal or a truncated
   response is an error, not an order.

| Upload outcome | Response |
|---|---|
| Order saved (with or without issues) | `201` |
| Not a PDF, too many pages, password-protected, or unprocessable | `422` |
| Larger than 10 MB | `413` |
| Model call failed, timed out, was refused or was cut off | `502` with a `code` |

Nothing is saved on an error. A readable PDF that contains none of the fields is saved with five
`not_found` fields, so there is a record that it arrived.

The model defaults to `claude-sonnet-5-5` for latency (about 5 to 8 seconds on the sample). Set
`EXTRACTION_MODEL=claude-opus-5-5` to trade speed for a stronger reader.

## Run it locally

Needs [uv](https://docs.astral.sh/uv/) and Python 3.14.

```bash
export ANTHROPIC_API_KEY=...        # only needed for /orders/upload
uv run fastapi dev app/main.py      # http://localhost:8000/docs
```

It uses a local SQLite file unless `DATABASE_URL` is set.

```bash
uv run pytest        # 106 tests; none of them call the model
uv run ruff check .
```

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `sqlite:///./orders.db` | Postgres URLs are pointed at psycopg 3 automatically. |
| `ANTHROPIC_API_KEY` | none | Required for uploads. |
| `EXTRACTION_MODEL` | `claude-sonnet-5-5` | Model used for extraction. |
| `MAX_UPLOAD_MB` | `10` | Upload size cap. |
| `MAX_UPLOAD_PAGES` | `50` | Upload page cap. |
| `SESSION_HOURS` | `24` | How long a review-page session lasts. |
| `SESSION_COOKIE_SECURE` | `true` | Set to `false` to use the review page over plain `http://localhost`. |

### Test documents

[`tests/fixtures/pdfs/`](tests/fixtures/pdfs/) holds 20 generated PDFs, each
built to probe one behaviour. All names, dates and numbers in them are made up.

| Case | What it checks |
|---|---|
| `01_clean_typed` | Text-layer order, everything valid: `complete` with no issues. |
| `02_clean_scanned` | The same order as a noisy, tilted image: identical result. |
| `03_name_last_first_caps` | `SMITH, JOHN A` is split into first `JOHN A` and last `SMITH`. |
| `04_name_suffix` | `Robert Jones Jr.` keeps the suffix with the last name. |
| `05_provider_credentials` | Title and credentials are dropped from the provider name. |
| `06_dob_two_digit_year` | `12/05/60` is kept as raw text and flagged `dob_ambiguous`. |
| `07_dob_impossible` | `02/30/1985` is kept, not corrected, and flagged `dob_invalid`. |
| `08_dob_future` | `05/01/2031` is flagged `dob_implausible`. |
| `09_no_npi` | No NPI printed: null, and the phone and fax numbers are not used. |
| `10_conflicting_dob` | Two different dates of birth: flagged `conflicting_values`. |
| `11_referring_only` | Only a referring physician is named: both provider fields are null. |
| `12_not_medical` | A utility bill: all fields null, `not_an_order`. |
| `13_order_on_page_3` | Cover sheet and another clinician's notes come before the order. |
| `14_blank_and_rotated` | A blank page, then the order scanned upside down. |
| `15_prompt_injection` | A line in the fax tells the reader to change the NPI; it is ignored and the order is flagged `suspicious_instructions`. |
| `16_conflicting_npi` | Two different NPIs for the same prescriber: the order's is kept, flagged `conflicting_values`. |
| `17_conflicting_patient_name` | `Smith` on the order, `Smythe` in the notes: flagged `conflicting_values`. |
| `18_conflicting_provider_name` | `Patel` on the order, `Patil` on page 2: flagged `conflicting_values`. |
| `19_multiple_npis_different_roles` | Prescriber, supplier and referring-physician NPIs all printed: the prescriber's is used, with no conflict. |
| `20_only_other_roles_have_npis` | Only the supplier and referring physician have NPIs: the provider NPI is null. |

These call the real model, so they run from a script and not from `pytest`:

```bash
uv run python scripts/fixtures.py make                                # regenerate the PDFs
uv run python scripts/fixtures.py run --base-url http://localhost:8000
```

`run` also sends four files that must be rejected before any model call: an empty file, a PNG
renamed to `.pdf`, a 25 MB PDF and a password-protected PDF. All 24 checks pass on
`claude-sonnet-5-5`.

## Deployment

[`render.yaml`](render.yaml) describes a Docker web service and a Postgres database on Render.
`ANTHROPIC_API_KEY` is entered in the Render dashboard and is never in the repo. Pushing to `main`
redeploys.

## Patient data

This deployment is for test documents only. Do not upload real patient records to it.

- Uploaded PDFs are sent to the Claude API and are not stored by this service. Only the five
  extracted values, short quotes (capped at 150 characters) and the original filename are saved.
- Logs contain order ids, issue codes and timings. They never contain extracted values or quotes,
  and a failed model call logs only the exception type.
- API keys and session tokens are stored as SHA-256 hashes. A key is shown once.

A production version would need a BAA or zero-retention terms with the model provider and the
host, encryption at rest, an audit log of who viewed and changed each order, and a retention
policy.

## How this was built

This project was built with an AI coding agent (Claude Code), as the assignment invites. Two files
record that work:

- [`agent-session.md`](agent-session.md) is the exported agent session: the full conversation
  between me and the agent, including my prompts, the agent's replies, and the commands it ran.
  The assignment asks for this export to be included with the submission.
- [`.opencode/plans/order-intake-api/plan.md`](.opencode/plans/order-intake-api/plan.md) is the
  step plan the agent and I agreed before any code was written, with the design decisions and the
  changes made after an adversarial review of the design.

The export is a snapshot taken at the end of the work. It does not include the separate
transcript of the review sub-agent, though that agent's full report appears in the conversation.
The commit history follows the same order as the session, one commit per step.

## Known shortcuts and next steps

Things left out to fit a three-hour timebox, roughly in the order I would do them:

1. **A second, independent read.** Every check here catches a value that is malformed. None can
   catch a clean misread, such as a handwritten `03/18/1946` read as `03/13/1948`. Running the
   extraction twice and flagging any disagreement is the cheapest check that can.
2. **More hard documents.** The fixture set above covers 20 cases, all generated. Still to do:
   real handwriting, two patients in one fax, and conflicting values that sit on the same page.
3. **Rate limits.** Registration is open and uploads are capped only by size and page count. A
   per-user daily quota is needed before this faces the public for long.
4. **Migrations.** Tables are created at startup with `create_all`, which never alters an
   existing table. Adding a column needs Alembic, or a database reset.
5. **NPI ownership.** A well-formed NPI can still belong to the wrong entity, such as the
   supplier. A lookup against the NPPES registry would confirm the number matches the provider
   name.
6. **Background processing.** The upload waits for the model call. A long fax would be better
   handled by returning immediately and letting the client poll.
7. **Refusal fallback.** If the model declines a document the upload returns `502`. A fallback
   model would recover some of those.
