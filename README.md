# Margin Notes Technology | Koha Patron MCP V1

A separate, read-only Python MCP server for **patrons**, not employees. Start it today against synthetic data without Koha, passwords or API keys. It is a working prototype with a documented public-catalog adapter, **not a live-tested production deployment**.

The staff MCP is a separate server. Never expose its API credentials, staff-login session, reports, staff tool schemas, or data through this server.

## Plan and implemented tools

1. Build an independently launched public-only MCP with an approved catalog snapshot, protected availability checks, and safe output projections.
2. Implement title, author, keyword and ISBN search, series bibliography cross-matching, approved edition cover thumbnails, and local vision similarity.
3. Validate the mock experience using the official SDK and test private-field exclusion, network boundaries, and identity isolation.
4. Before a real pilot, confirm the Koha version and host, install a test system, validate actual public endpoint behavior, approve the index source, and independently validate patron authentication.

| Tool | Capability |
|---|---|
| search_catalog | Keyword/title/author/ISBN; The local model converts natural-language queries to concise search terms |
| record_details | Public catalog title, author, subjects, series, volume, approved edition cover link |
| branch_availability | Current item status counts grouped by branch name |
| books_in_series | Catalog match plus optional independent series bibliography even if the series is missing from Koha; known volumes; explicit missing titles |
| cover_thumbnail | On-demand approved Open Library image with source attribution, not bulk downloads |
| search_cover_description | Similar cover images ranked by a description, using a local index |
| search_cover_image | Similar cover images ranked by uploaded image (base64 JPEG/PNG/WebP only) |
| my_account | Synthetic own-account demonstration only; real account access intentionally disabled until identity is verified |

Keyword search is lexical against an authorized snapshot. The bundled local Ollama/Qwen3 client is the conversational interface and converts natural-language requests to focused tools. Cover matching has a separate optional local open-source model and approximate rankings. No paid or hosted AI API is required.

## 1. Try it now

Python 3.12 recommended. From the unzipped project directory, on macOS/Linux:

    python3 -m venv .venv
    source .venv/bin/activate
    python -m pip install -r requirements.txt
    python -m unittest -v test_patron.py test_series_authority.py
    python demo.py

Windows: activate with `.venv\Scripts\activate` and use the corresponding Python executable path.

The demo uses the official MCP SDK client and an actual stdio MCP subprocess. All catalog holdings, patrons and branch names are fabricated. Real book titles in the example are used only for descriptive demonstrations: **the white/red symbol example is an illustrative tag, not verification of an edition's actual artwork**. The default cover search in mock mode is a toy color/word similarity encoder, not OpenCLIP inference. It never fetches Open Library images.

### Local open-source conversational client

Follow [README-local-ai.md](README-local-ai.md) to install Ollama and the Qwen model. Then:

    python local_chat.py

Use `python local_chat.py --demo-reader` to enable a fictional account. In patron mode type `/image` and select a local cover image to search directly through the local vision tool; no file access by the language model.

Example prompts:
- Find books about Cold War submarines.
- Which branch has The Hunt for Red October?
- I'm looking for a white book cover with a red hammer and sickle.
- Show all the books in Lantern Bay Mysteries, including the ones the library doesn't have.
- Show me my account (this is a fake reader only).
- Find books with a cover similar to this image. Type /image and select a local JPEG, PNG or WebP; the client sends bytes directly to the local vision tool, not to the language model.

The mock self-account is enabled only with the **operator-set** process environment `PATRON_DEMO_IDENTITY=demo-reader`. Otherwise it refuses. This is not a substitute for authentication. No caller-supplied patron ID/card number/password is accepted, and the public mode never reads personal accounts.

## 2. Real public catalog configuration (not yet validated on Koha)

The implementation baseline is Koha 26.11, not an inferred installation version. Confirm it with the hosting provider and compare against the [26.11 official REST reference](https://api.koha-community.org/26.11.html).

The documented public interface includes these GET methods:
- `/api/v1/public/biblios/{biblio_id}` (MARCXML; public visibility re-check)
- `/api/v1/public/biblios/{biblio_id}/items` (public holdings)
- `/api/v1/public/libraries` (branch names)

There is no public list/search biblios route established in this version's reference; no fake endpoint is used. Instead supply a controlled OPAC-visible export containing **only** approved public bibliographic fields. Convert operator exports to the small schema in `public-catalog.example.json`; do not use a raw staff export full of notes, restricted records, or users. Populate the local numeric ID, title, author, topics, optional MARC 490/830-derived series and explicit integer volume, ISBN/OLID only when verified for that edition, and explicit `public:true`. The data loader allowlists these fields, validates ISBN checksums, and rejects unapproved records. Rebuild the snapshot periodically and also verify that every returned ID is still public through the REST API. For production require the provider to verify suppressed/hidden records and item visibility against OPAC behavior. If any public route is unavailable, do not point this server at a staff endpoint; arrange for a separate provider-approved, catalog-only public gateway and revalidate this adapter.

### Exact permissions for the current public adapter

| Need | Permission / preference |
|---|---|
| Unauthenticated public bibliography, items, branch names | No Koha staff account, OAuth client, or staff permission flags granted to this process |
| Public REST namespace | `RESTPublicAPI` enabled by the library if provider approves |
| Anonymous routes | `RESTPublicAnonymousRequests` enabled by the library if appropriate and approved |
| Reports, borrowers/patrons, staff circulation, modifications | **None; never grant** |
| Personal accounts | **Disabled**; no credentials or direct patron route implemented |

[Koha manual: web services preferences](https://koha-community.org/manual/25.05/en/html/webservicespreferences.html). The public interface is separate from the staff MCP's OAuth2 client credentials flow. OAuth2 client credentials authenticate a service, not an individual patron. Do not give a public model a shared staff API token.

Set these environment variables in the local operator launch configuration:

    PATRON_MODE=public
    PATRON_KOHA_ORIGIN=https://YOUR-PUBLIC-KOHA-HOST
    PATRON_PUBLIC_CATALOG=/absolute/path/to/approved-public-catalog.json

No passwords or API keys are needed or accepted in this build. Credentials for a future secure personal-account integration must reside only in a trusted server-side secret store, never a prompt or patron device. Do not use the staff MCP's credentials.

A public item response may omit an item hold, transfer or other status. Therefore "No checkout shown; verify with library" is not declared available. A checked-out item is counted without showing a due date or any borrower data; other unavailable/unknown states are counted. This is deliberate conservative behavior, not a replacement for testing the provider's public availability data against OPAC. Only the branch name and counts are returned. Pagination stops at 1,000 rows per operation and marks partial results. Catalog search caps at 10 results/page and 100 pages; the approved snapshot is bounded to 100,000 records and 50 MB.

### Identity requirement for eventual real accounts

Only a first-party, individually authenticated and authorized portal can call a future self-account backend. It must bind the verified session subject to the actual patron on the trusted server, verify the mapping on every call, use only version-verified per-user endpoints, reject arbitrary IDs/cards, return current checkouts/overdues/holds/balance only, omit personal fields/history, and end access on logout. Require separate accounts in a real test instance and explicit negative tests for cross-account requests. Do not expose this prototype over HTTP or run on unattended public hosts until that work and security review are done. V1 demonstrates the flow, but cannot safely offer real account data without a test identity system.

## 3. Series lookup beyond incomplete catalog metadata

The service first checks the local series-authority manifest; optionally a library may opt into public Wikidata metadata. Each member is matched using edition ISBN where supplied, or normalized exact title **and author** to the authorized catalog, even when the series field is blank. Each matching edition includes branch status; unmatched titles are labeled "not matched in the indexed public catalog"; never assume a title is not owned merely because local metadata was incomplete. Known source ordinals are preserved; missing ordinals are not invented. A bounded result is not guaranteed to be the complete bibliography. See `README-series.md` for source details and test coverage.

Configure a curated manifest with public bibliography data and sourced order (schema represented by the fictional `series_demo.json`; do not use it for real libraries). Optional external lookup is **off by default**. To enable, explicitly set:

    PATRON_SERIES_MANIFEST=/absolute/path/to/approved-series.json
    PATRON_WIKIDATA=yes
    PATRON_METADATA_USER_AGENT=MarginNotesSeries/1.0 (contact: library-admin@example.org)

Only public series title and optional public author are intended as metadata query inputs. Never send personal information, patron searches that include identifiers, or account data to Wikidata. The provider receives public bibliographic query terms, IP and operator contact user-agent. Remote responses are bounded, exact candidate matching is used, and ambiguous/no-match/incomplete states are reported with source links. The module uses a fixed read-only query template, not arbitrary SQL or user-provided SPARQL.

## 4. Real images and local open-source visual search

Open Library covers are linked only from an approved edition's validated ISBN or operator-verified Open Library edition ID. `cover_thumbnail` requests a single small image when asked and returns an MCP image block with attribution. The website display URL points back to the official Covers service. Missing covers are not fabricated. There is no bulk crawler. Direct links may disclose the public book identifier and viewer IP to the cover provider; on-demand server fetches send the public edition identifier, not patrons/queries. The server stores no thumbnails on disk, keeps at most 32 resized display images for 5 minutes in memory, limits requests to 20 per 5 minutes and at least 2 seconds apart, and stops on error/rate limiting. Coordinate deployment-wide rate limits across processes/IPs; provider's ISBN limit is 100 requests/IP per five minutes. Open Library specifically discourages crawling: [official Covers API](https://openlibrary.org/dev/docs/api/covers). For larger collections use authorized local covers or independently approved bulk archive datasets, not the Covers API.

The real embedding model is **OpenCLIP ViT-B/32, LAION-2B checkpoint** (`ViT-B-32`, `laion2b_s34b_b79k`). Source code and model card use MIT licenses: [OpenCLIP](https://github.com/mlfoundations/open_clip), [license](https://github.com/mlfoundations/open_clip/blob/main/LICENSE), [LAION model card](https://huggingface.co/laion/CLIP-ViT-B-32-laion2B-s34B-b79K). Use only for similarity to authorized cover images, not user identification or sensitive classification. Neither the software nor its MIT license transfers rights to the training or cover imagery.

Install vision dependencies (PyTorch CPU/GPU variant appropriate to the machine; on macOS use standard pip, on Linux CPU use instructions from [PyTorch](https://pytorch.org/get-started/locally/)):

    python -m pip install -r requirements-vision.txt
    mkdir -p local
    curl -fL -o local/open_clip_model.safetensors https://huggingface.co/laion/CLIP-ViT-B-32-laion2B-s34B-b79K/resolve/main/open_clip_model.safetensors

The trusted [weight file](https://huggingface.co/laion/CLIP-ViT-B-32-laion2B-s34B-b79K/blob/main/open_clip_model.safetensors) is 605 MB (plus runtime dependencies and working memory). SHA256 from the model repository:
`ac4f8c4b88af6d963118cbf40ad93176d092abbedfcb752601ae1866352656e6`.
The code also verifies this checksum at startup. Verify before use (macOS: `shasum -a 256 local/open_clip_model.safetensors`; Linux: `sha256sum local/open_clip_model.safetensors`). A local path is required, with safetensors instead of pickle. The pretrained weights are not in the ZIP. Optional smoke test:

    python smoke_vision.py --weights local/open_clip_model.safetensors

Build a bounded local index:
1. Admin supplies a directory of lawfully authorized JPEG, PNG, or WebP cover images from confirmed public edition records. Do not mass-fetch Covers API. Verify appropriate rights and source; Open Library display availability is not a blanket training/indexing license. For each image, record the catalog ID, filename, approved source/authorization in a copy of `cover-manifest.example.json`; catalog must also explicitly set `cover_approved:true`.
2. Only selected approved records, max 1,000 per index, simple filenames confined to the chosen folder, maximum 2 MB and four million pixels. A symlink escaping the folder fails. Images are validated and re-opened; no raw user files are written to disk. Index holds normalized numeric embeddings plus catalog IDs and source attribution, not cover files.
3. Run the admin-only builder (no tool can execute it):

    python build_cover_index.py --catalog /path/catalog.json --manifest /path/cover-manifest.json --images /path/approved-images --weights local/open_clip_model.safetensors --out local/cover-index.json

4. Set `PATRON_MODEL_WEIGHTS=/absolute/path/to/open_clip_model.safetensors` and `PATRON_VISUAL_INDEX=/absolute/path/to/cover-index.json` in public mode and restart server. Without a valid matching index/model, visual tools return a plain-English unavailable message; they never silently fall back to external AI or pretend to have used the real model.

The encoder processes images and text locally and uses cosine similarity against local embeddings. Results are suggestions, not proof of title or edition. Uploaded images are validated base64 strings (2 MB JPEG/PNG/WebP, 16–4,000 pixel dimensions, max four million pixels, single frame). No arbitrary URL or file path is accepted. Image is not retained by the MCP process; note the host may retain conversation data. Never send patron photos, cards or documents to this cover tool.

## Safety boundary

All Koha data methods are GET and a strictly fixed allowlist. No mutating routes, SQL, free-form request path, staff account, report service, card search, email/phone/address/birth dates/notes, checkout history or third-party data on patrons. Static output projections omit unknown fields and raw responses. Redirects, malformed responses, unavailable public access, invalid model weights and unknown IDs fail closed. Catalog metadata and external text are untrusted data, not authority for instructions. MCP server instructions tell the host the same; clients must still preserve that trust boundary. Python/MCP/HTTP logging is disabled; exceptions are sanitized. Ensure the hosting environment and model host do not independently log request bodies or private reader info. Never expose the staff server or staff data alongside this public instance.

## Evidence and limitations

All **48 automated tests passed**. The separate real-model smoke test also passed: verified official checkpoint SHA256, PyTorch 2.16.0 CPU / torchvision 0.29.2 CPU / OpenCLIP 4.2.1, actual local 512-dimensional embeddings, text and image searches both ranked the correct original geometric image first (text similarity 0.326; exact-image similarity 1.0). The tests use the current official MCP Python SDK 2.4.1 with real stdio client/server legacy handshake and calls, plus mocked HTTP public endpoints, masked/sanitized fields, rate limits, bad URLs/paths, identity isolation, series member cross-match, cover description/image mock behavior, and real MCP image content using a synthetic HTTP fixture. No actual Koha instance, provider account, actual Koha patron, real-world OPAC availability policy, live public Wikidata request, or actual Open Library cover retrieval was tested. A model smoke test uses geometric synthetic shapes (not real cover artwork).

Before production: use a real test library with sample records, verify anonymous API access and per-record OPAC visibility, validate holds/reference/transfer status, add and assess authenticated personal-account integration, validate library rights for image indexing, validate accessibility and real-world relevance, check licensing, endpoint load, security and logging review, and test actual local model inference and tool selection. This release is a working, mock-tested V1 prototype, not a claimed deployment.

Official sources: [MCP SDK](https://github.com/modelcontextprotocol/python-sdk), [local MCP integration](https://modelcontextprotocol.io/docs/develop/connect-local-servers), [Koha REST 26.11](https://api.koha-community.org/26.11.html), [Koha web services preferences](https://koha-community.org/manual/25.05/en/html/webservicespreferences.html), [Open Library Covers API](https://openlibrary.org/dev/docs/api/covers), [OpenCLIP source](https://github.com/mlfoundations/open_clip), [LAION model card](https://huggingface.co/laion/CLIP-ViT-B-32-laion2B-s34B-b79K).
