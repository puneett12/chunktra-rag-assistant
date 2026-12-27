# Chunktra — Enterprise RAG Document Assistant

[![tests](https://github.com/puneett12/chunktra-rag-assistant/actions/workflows/tests.yml/badge.svg)](https://github.com/puneett12/chunktra-rag-assistant/actions/workflows/tests.yml)

Ask a question about your own documents. Get an answer with the exact clause
quoted and a pointer to the page it came from — or an honest "the documents
don't cover this."

Runs entirely on a laptop. No API keys, no per-query cost. An online LLM is optional.

**Live: [chunktra.taild61c19.ts.net](https://chunktra.taild61c19.ts.net)**. Anyone can
sign up and ask about 99 public contracts and a few made-up samples. It runs on my
own laptop, so if it does not open, the laptop is asleep.

- **Answers with proof.** Every answer links to the passage it came from.
- **Permissions inside the search.** People only get answers from documents they
  may read: [0 leaks in 128 searches](#permissions-proving-nothing-leaks).
- **An agent that stops for approval.** It reviews a contract for renewal, works
  out the notice deadline and drafts the emails. A person decides on each one.
- **Measured, not claimed.** The right clause reaches the top 5 for
  [76.8% of 392 questions](#benchmark-cuad-392-questions-over-98-real-contracts)
  on real contracts, against answers marked by lawyers.

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/logo-dark.svg">
    <img src="docs/logo.svg" alt="Chunktra" width="420">
  </picture>
</p>

---

## The problem

A procurement manager is asked something that sounds simple: *"Can we get out
of the ABC Company contract this year, and what would it cost us?"*

The answer exists. It is in a 47-page agreement, in a clause that reads *"either
party may give ninety (90) days written notice prior to the end of the
then-current term."* Finding it takes most of an hour — not because the work is
difficult, but because it is scattered: across a document nobody has read end to
end, an amendment filed separately that quietly changed the fee cap, and an
internal policy setting a ceiling the contract may or may not breach.

Then the actual work begins. Email the contract owner. Set a reminder before the
notice deadline. Open a ticket so it doesn't get dropped during a busy quarter.
Another hour, most of it copying facts from one window into another.

Multiply by four hundred contracts and a renewal calendar that never stops. The
failure mode isn't someone getting an answer wrong — it's an agreement renewing
automatically because the deadline passed while the question sat in an inbox.

### Why the obvious fixes don't work

**Keyword search** matches strings; people ask questions. Searching *"termination
notice period"* will not surface *"either party may give ninety days written
notice"* — the two phrases share no words.

**A general-purpose chatbot** has never seen your contract. It read a great many
contracts during training, most of which say 30, 60 or 90 days, so it produces a
confident, plausible answer. An unsourced answer is indistinguishable from a
correct one until somebody checks, and nobody checks an answer that sounds right.

**Pasting the document into a chat window** genuinely works, and for a single
document it is the correct answer. It breaks at four hundred documents, where you
no longer know which one to paste — and it assumes everyone may read everything.

### The problem, stated

Organisations need to ask natural-language questions of their own documents and
receive answers that are **verifiable** (every claim traceable to a specific
page) and **permission-respecting** (you only retrieve from what you may read) —
and then have the routine follow-up work carried out automatically, under human
approval, rather than by hand.

### What this does not solve

- **It is not legal advice.** It locates and quotes what a document says.
  Deciding what to do about it is a person's job.
- **It cannot read what it cannot parse.** Scanned, image-only contracts are not
  OCR'd yet, so nothing in them can be found.
- **It does not resolve contradictions.** If three versions of a policy disagree,
  it faithfully surfaces whichever it retrieves. RAG makes conflicting documents
  visible rather than fixing them.
- **It does not decide.** The agent finds facts, flags problems and writes
  drafts. Nothing is saved until a person approves it, and nothing is ever sent.

---

## The website

| Page | What it does |
|---|---|
| **Ask** | Ask a question and read the answer. Click a citation to see the passage beside it, with the closest sentence marked |
| **Renewal review** | Pick a contract, watch the agent's steps live, see the quote behind each fact, then approve, edit or reject every draft |
| **Documents** | Search the documents you may see, and ask about one or review it. Admins can upload new ones |
| **Settings** | Your profile, search preferences and usage. Admins also manage people's access. Plans and Billing are labelled samples |

Log in with an email address or, once set up, with Google. Without login, an
"Acting as" menu switches between four demo users, so the same question can be
asked as a guest and as a board member. It works in light and dark mode and on a
phone.

**An answer beside its clause.** The sentence closest to the answer is marked, so
it can be checked at a glance.

![An answer about the notice period in the ABC Company sample, with the clause it came from beside it and the closest sentence highlighted](docs/answer.png)

**A finished renewal review.** Problems come first, each with the policy section
it breaks. The 4% price limit is selected here: it comes from a separate
amendment, and the backup checklist found it, not the agent. The drafts to
approve, edit or reject are further down the page.

![A renewal review of the ABC Company sample: a missed notice deadline, a price rise above policy, and seven facts with the quote behind one of them](docs/renewal-review.png)

Both show real runs on the synthetic sample contracts, with a made-up user.

---

## Results

Every number below was measured, not estimated, and every change was kept or
dropped on what the measurement said. Changes with no measurable effect are
listed too.

**Recall@5**: did the correct passage reach the top 5? If it didn't, the model
never sees it and no prompting recovers it.
**MRR**: how high it ranked. 1.0 means always first.

### Benchmark: CUAD, 392 questions over 98 real contracts

Questions are generated from [CUAD](https://zenodo.org/records/4595826)'s expert
clause annotations (8 clause types such as Governing Law, Renewal Term and Cap
On Liability) and searched against the whole index (105 documents and 7,606
chunks as of Phase 4; 103 documents and 7,571 chunks for the Phase 3 rows).
Reproduce with `python eval/build_cuad_questions.py`, then
`python eval/run_eval.py --questions eval/questions_cuad.yaml`.

| Change | Recall@5 | MRR | Verdict |
|---|---|---|---|
| Baseline: hybrid + rerank, 30 candidates | 72.7% | 0.559 | |
| Chunk overlap starts on a whole word | 73.5% | | Kept (fixes a real bug), but within noise |
| Strip repeating page footers | 73.5% | | Kept, no measurable effect |
| 100 candidates to the reranker | 81.4% | 0.603 | Accurate but about 3.7× slower |
| Phase 4 index: +2 restricted samples, −1 stray file | 73.5% | 0.564 | No effect |
| Permission filtering, searching as a public user | 73.5% | 0.563 | No accuracy cost; about +22 ms per query |

The noise floor is about 5 questions (1.3%); smaller differences are not
claimed as improvements.

**A scoring correction, not an improvement.** Every CUAD score on this page
counts only the first clause the lawyers highlighted for each question. For 91
of the 392 questions they highlighted several, so returning another correct
clause was marked as a miss. The evaluation now accepts any of them and prints
both scores. The same search results, scored both ways:

| Scoring | Recall@5 | MRR |
|---|---|---|
| First highlight only (every other CUAD score here) | 73.5% (288) | 0.563 |
| Any highlighted clause *(baseline from now on)* | 76.8% (301) | 0.609 |

**Where the misses come from.** About 98% of misses found the right contract
but the wrong passage. One cause: a question about one contract's governing law
competes with the governing-law clauses of roughly 80 other contracts for the
reranker's 30 slots.

**Testing that theory on Governing Law (81 questions):**

| Configuration | Recall@5 | Mean latency |
|---|---|---|
| 30 candidates, all contracts | 66.7% | 992 ms |
| 100 candidates, all contracts | 82.7% | 3,731 ms |
| 30 candidates, only the right contract *(oracle)* | 81.5% | 925 ms |

Searching only the right contract matches the 100-candidate recall at a quarter
of the time, so the theory holds. The oracle row is a **ceiling, not a result**:
the evaluation told the system which contract to search.

**Choosing the default candidate count.** All 392 questions, three runs back to
back on the same laptop:

| Candidates | Recall@5 | MRR | Mean latency |
|---|---|---|---|
| 30 *(default)* | 73.5% (288) | 0.563 | 1,144 ms |
| 50 | 76.3% (299) | 0.574 | 1,743 ms |
| 100 | 81.6% (320) | 0.605 | 3,283 ms |

The rule set beforehand was the smallest count within 5 questions of the best,
at 1.5 seconds or less. No setting met both halves, so the default stays at 30,
the only one inside the latency limit. That is a trade, not a free choice: 100
candidates answers 32 more questions at 2.9× the time. Set `CANDIDATES=100` in
`.env` to prefer accuracy.

### Everyday wording: a known weakness

People ask whether liability is "capped"; contracts say "limitation of
liability". Another 100 questions ask about 5 clause types in everyday words, 20
each, with the wordings fixed before the run:

| Clause type | Recall@5 |
|---|---|
| Assignment | 13 / 20 |
| Audit rights | 13 / 20 |
| Liability cap | 10 / 20 |
| Renewal | 10 / 20 |
| Termination for convenience | 10 / 20 |
| **All** | **56 / 100** |

All 44 misses found the right contract but the wrong passage. Asking for the
"limitation of liability" instead of a "cap" fixed 10 of the 24 liability misses
in the main CUAD set and broke none, so the wording is a real cause. A small
glossary that adds the contract's terms to a question is built
(`data/glossary.yaml`) but **not yet measured, so it is off** (`GLOSSARY=false`).
This set was run before the exact vector search described below.

### Two-stage retrieval: working out the contract

The real version has to work out the contract itself. Stage 1 runs a wide,
cheap search and lets every chunk vote for its own contract; stage 2 searches
only inside the top 3. On the hand-written set:

| Configuration | Recall@5 | Stage 1 correct | Mean latency |
|---|---|---|---|
| No scoping | 100% | | 903 ms |
| Scoping, raw vote count | 83.3% | 20 / 24 | 899 ms |
| Scoping, vote adjusted for contract length | 100% | 24 / 24 | 840 ms |

A raw vote count favours long contracts, which simply have more chunks to vote
with; a 3-chunk amendment lost to 150-chunk contracts. Dividing each total by
the square root of the contract's chunk count fixed all four misses. Stage 1
itself costs about 25 ms; the reranker is about 90% of query time.

On the full CUAD set (392 questions, 98 contracts), with the pass rule written
down before the run:

| Configuration | Recall@5 | MRR | Stage 1 correct | Mean latency |
|---|---|---|---|---|
| No scoping | 73.5% (288) | 0.563 | | 1,298 ms |
| Scoping, raw vote count | 74.2% (291) | 0.574 | 98.2% | 1,521 ms |
| Scoping, vote adjusted for contract length | 75.3% (295) | 0.581 | 99.7% (391) | 1,501 ms |

The rule was: turn scoping on only if it gains more than 5 questions, stage 1
is right at least 97% of the time, and latency stays within about 10%. Stage 1
passed easily and accuracy passed narrowly (+7 questions against a noise floor
of about 5), but latency rose 16%, so scoping stays **off by default**
(`AUTO_SCOPE=false`). Stage 1 itself costs only about 65 ms; most of the rise
was in the reranker, which does the same amount of work in both setups, so it
may be laptop noise. That needs its own measurement before the rule is revisited.

### Exact vector search: the same answer every time

ChromaDB's vector query is approximate: it follows links between similar chunks
and can skip a small document entirely. For one hand-written question the right
passage was the best match of all, yet 3 of 6 fresh starts did not find it.
Search now compares the question with every chunk the user may see:

| | Approximate | Exact |
|---|---|---|
| That passage found, fresh starts | 3 of 6 | 6 of 6 |
| CUAD, any highlighted clause | 301 / 392 | 301 / 392 |
| Query time, old and new alternating on 44 questions | 1,182 ms | 1,151 ms |

The separate full CUAD runs took 1,109 ms before and 1,236 ms after, just over
the 10% limit set beforehand. The search step had become faster (45 to 15 ms)
and the difference was in the reranker, which had not changed. So the two were
timed again on the same questions, taking turns, and exact search was no slower.

### Permissions: proving nothing leaks

Two synthetic restricted documents (HR salary bands, board minutes) sit in the
index alongside the public contracts. Each contains a few strings that appear
nowhere else, such as a project codename, so a leak is an exact text match
rather than a judgement call.

The leak tests build a tiny index through the real storage code and set up the
worst case every time: the restricted chunks are the closest vectors, the best
keyword matches and the reranker's favourites. A public user still never gets
one back, on any path: vector, keyword, single-document or two-stage search.
An HR user does get the HR document, and nobody gets an unlabelled one.

To check that the tests can fail, each protection was removed in turn, 18 ways
in all (filter dropped, filter applied after the top-k cut, OR swapped for AND,
and so on). A test failed every time.

`make leaks` then checks the real index. Every demo user asks 8 questions aimed
at the restricted documents through 4 search modes, including one that names the
document directly. It fails if anything restricted comes back, if the people who
*may* see a document cannot find it, or if labels changed since the last ingest.

| User | Restricted passages leaked | Own documents found |
|---|---|---|
| Guest | 0 | |
| HR manager | 0 | 4 / 4 |
| Board member | 0 | 4 / 4 |
| Admin | 0 | 8 / 8 |

That is 0 leaks in 128 searches. It covers what search returns, which is all the
model is ever shown.

### The renewal agent: 7 facts from each contract

The agent was built around one synthetic contract, so it was tested on real CUAD
contracts, taken at even steps from the 37 with a marked renewal clause. The
answers and both targets were fixed before each run. "Not found" is the right
answer when a contract does not say.

The first run missed the target for wrong facts. The agent got one round of
fixes, then ran on 8 contracts neither it nor its fixes had seen:

| Real contracts, 56 facts each run | First run | After the fixes, 8 new contracts | Target |
|---|---|---|---|
| Correct | 40 (71.4%) | **45 (80.4%)** | at least 70% |
| Wrong value | 6 (10.7%) | **2 (3.6%)** | at most 5% |
| Said "not found" but it was there | 10 | 9 | none set |

The first run also covered the two synthetic samples, 14 of 14, which made it 54
of 70 correct and 6 wrong (8.6%). They are still 14 of 14 after the fixes.

- **What was wrong:** the quotes were real, but some were about something else,
  such as 10 days to fix a breach read as notice to stop a renewal. Now one
  sentence has to be about the fact, hold the value, and match what the LLM said.
- **It still misses a lot.** Many right answers are a correct "not found". Of the
  31 facts the new contracts do state, it found 21 (68%), 19 of them without the
  checklist. In the first run, on real contracts, it was 21 of 34 (62%).
- **No wrong notice deadline in either run.** Of the 9 contracts that have one,
  the agent gave the right date for 4 and no date for 5.
- **The 2 wrong facts:** a renewal length given as the first term, and a gas
  imbalance adjustment read as a price limit.

Small samples, and different contracts in each run, so these are indications and
not precise rates. `make agent-eval` runs the first set in about half an hour;
the second is `eval/agent_eval.py --answers eval/renewal_answers_2.yaml`.

### Hand-written set: 24 questions plus 3 unanswerable

| Change | Recall@5 | MRR |
|---|---|---|
| Questions that don't name their document | 54.2% | 0.493 |
| Questions that name their document | 62.5% | |
| Contextual chunk headers (document + section prefixed before indexing) | 100% | 0.847 |

Contextual headers were the largest single gain. Without them, a chunk of a
termination clause doesn't know which contract it belongs to, so every
contract's termination clause looks the same to the search.

Run everything in one go with `make report` (about 40 minutes, results saved to
`eval/results/`), or `bash eval/report.sh quick` for the hand-written set only.

---

## Status

All 7 phases complete.

- [x] **Phase 1**: Baseline RAG: parse, chunk, embed, retrieve, cite
- [x] **Phase 2**: Evaluation harness and baseline accuracy numbers
- [x] **Phase 3**: Retrieval quality: CUAD benchmark, contextual headers, two-stage retrieval
  - [x] CUAD benchmark (392 questions), contextual headers, overlap and footer fixes
  - [x] Document-scoped search, oracle ceiling, stage-1 contract identification
  - [x] Stage-1 scoping measured on full CUAD (+7 questions, but too slow: stays off)
  - [x] Default candidate count measured at 30, 50 and 100 (stays at 30 for latency)
  - [x] Evaluation accepts any clause the lawyers highlighted
  - [x] Exact vector search, replacing an approximate index that lost documents
  - [x] Cap On Liability diagnosed: everyday wording misses the contracts' terms
- [x] **Phase 4**: Roles, permission-filtered retrieval, audit log
  - [x] Documents labelled at ingest from `data/access.yaml`; unmatched files hidden
  - [x] Permissions enforced in every search path, with leak tests
  - [x] Demo users and an "acting as" picker in the interface
  - [x] Leak check in the evaluation report
  - [x] Audit log: who asked what, and which documents they were shown
- [x] **Phase 5**: Autonomous agent with approval gates
  - [x] Read-only tools (list, search, read a section), locked to the user's permissions
  - [x] The renewal review agent, stopping for approval
  - [x] Interface page and API access (`/reviews`)
  - [x] Evaluation: on 8 unseen contracts, 80% of facts correct and 3.6% wrong
- [x] **Phase 6**: Hardening
  - [x] Tests run on GitHub for every push, on Python 3.11 and 3.13
  - [x] Error handling: clear messages and a health check
  - [x] Caching of repeated questions, kept apart by permissions
  - [x] Docker: the page and the API with one command
- [x] **Phase 7**: Website, write-up
  - [x] Website: ask a question, with the exact clause beside the answer
  - [x] Website: renewal review and documents
  - [x] Website: log in and sign up, with optional Google sign-in
  - [x] Website: settings (Plans and Billing are samples)
  - [x] Website: admins upload documents and choose who can see them
  - [x] Live site: open sign-up, with daily limits for each person and the whole site
  - [x] Write-up

---

## Quick start

Requires Python 3.11+ and [Ollama](https://ollama.com).

```bash
ollama pull qwen2.5:7b-instruct     # 8 GB RAM? use llama3.2:3b
brew services start ollama          # or run `ollama serve` in another tab

make install
cp .env.example .env
cp data/samples/*.txt data/raw/
make ingest
```

Then start the API and the website, each in its own terminal (the website needs
Node.js 22+):

```bash
make api
```

```bash
make web
```

Open `localhost:3000` and ask: *"How much notice stops the ABC Company agreement
from renewing?"* The first question is slower, because the models have to load.

No Node.js? `make ui` starts a simpler Streamlit page that needs only Python.

| Command | Does |
|---|---|
| `make ingest` | Rebuild both indexes from `data/raw/` |
| `make api` | FastAPI at `localhost:8001` (docs at `/docs`) |
| `make web` | The website at `localhost:3000` (needs Node.js 22+, and `make api` running) |
| `make ui` | The simpler Streamlit page, instead of the two above |
| `make access EMAIL=<email> ROLE=<role>` | With login on: give an account `guest`, `hr`, `board` or `admin` access |
| `make accounts` | List the accounts and their access |
| `make eval` | Measure retrieval accuracy |
| `make review DOC=<document id>` | Review a contract for renewal, then approve or reject the drafts (add `AS=board` to act as another user) |
| `make agent-eval` | Test the renewal agent on 10 contracts (about half an hour) |
| `make leaks` | Check that restricted documents never reach the wrong user |
| `make report` | Run every evaluation and save the results |
| `make test` | Unit tests (the website's: `cd web && npm test`) |

Six synthetic sample documents ship in `data/samples/` so the project runs out
of the box: four public contracts and policies, and two restricted documents
for testing permissions. To see permissions at work, ask *"What did the Meridian
board decide about Project Kestrel?"* as a guest, then switch "Acting as" to
Board member.

### Login

Off by default, so anyone who opens the app picks a demo user. To have people
sign up and log in on the website, set `REQUIRE_LOGIN=true` in `.env` and
restart `make api`. "Acting as" then disappears, and the Streamlit page, which
has no login, turns itself off.

New accounts see public documents only. Sign up, then give yourself more:

```bash
make access EMAIL=you@example.com ROLE=admin
```

It works from the next click. The `X-User` header is no longer believed: the
server decides who is asking from a session cookie that scripts cannot read.
Accounts are kept in `data/accounts/`, ignored by git, with hashed passwords.

After that, an admin can do it on the website, under **Settings > People**: change
somebody's access, or reset a forgotten password. The API checks that the caller
is an admin every time, writes the change in the audit log first, and refuses to
let admins change themselves, so one always remains.

Admins can also **upload a document** on the Documents page. They choose who can
see it, with nothing chosen beforehand, and it can be searched straight away. The
file is kept in `data/raw/uploads/<access>/`: the folder is its label, so a later
`make ingest` cannot make it public by its name. To remove one, delete the file,
run `make ingest` and restart `make api`.

Settings also has your name and password, how you like to search, and your own
questions and reviews per day. **Plans and Billing are samples**: Chunktra has no
paid plans and takes no payments.

**Continue with Google** appears once it is set up, which is free:

1. In the [Google Cloud console](https://console.cloud.google.com/auth/clients),
   create an OAuth client of the type "Web application".
2. Add this authorized redirect URI:
   `http://localhost:3000/api/auth/google/callback`
3. Put the client's id and secret in `.env` as `GOOGLE_CLIENT_ID` and
   `GOOGLE_CLIENT_SECRET`, and restart `make api`.

Open the website at the address in `SITE_URL` (`http://localhost:3000`): changes
sent from any other address are refused.

### Letting other people in

`make web` is for development. To let others use Chunktra, there is a separate
version with its own data in `data/public/`: the synthetic samples and the CUAD
contracts, and none of your accounts, logs or uploads.

```bash
make public-setup
make public
```

It serves the finished website and the API together on `http://localhost:8080`,
for this computer only. To reach it from outside, a tunnel such as
[Tailscale Funnel](https://tailscale.com/docs/features/tailscale-funnel) gives it
an `https` address. Start it with that address, or logging in is refused:

```bash
make public URL=https://your-address.ts.net
```

- **Anyone can sign up,** and new accounts are guests, who see public documents
  only. `make public-access EMAIL= ROLE=` gives somebody more.
- **To invite people instead,** put `INVITE_ONLY=true` in `.env` and restart.
  Sign-up then needs a code from `make public-invite`, good for one person, for
  14 days.
- **Daily limits:** 50 questions and 5 renewal reviews for each person, and 200
  questions, 10 reviews and 20 new accounts for the whole site, because one person
  can make many accounts. Admins are not held to the site's. `.env.example` lists
  the settings.
- **It refuses to start** without login and all of these limits.
- The API's manual is hidden, `/health` says only whether it is ready, and large
  requests are refused before they are read.
- **It is up only while this computer is awake.** On a Mac, `make public` stops it
  from falling asleep by itself, but closing the lid takes the site offline.

### On a server

`docker-compose.site.yml` runs that same site on a small server that stays on: about
4 GB of memory, ARM or Intel, and no Ollama. An online LLM writes the answers there,
so **each question, and the passages found for it, is sent to that service**. The
site tells its visitors so. Search, permissions and logins stay on the server.

1. On your own computer, make one file of the documents, the index and the website.
   It holds no accounts, logs or keys:

   ```bash
   make public-setup
   make public-pack
   ```

2. On the server, clone this repository, and in its folder unpack that file with
   `tar xzf site.tgz`. The container runs as user 1000, which must own `data/`:
   `sudo chown -R 1000 data`.
3. Point a domain at the server, open ports 80 and 443, and put this in `.env`. Any
   service with an OpenAI-style API works; this is Cloudflare Workers AI:

   ```
   DOMAIN=your.address
   LLM_API=openai
   LLM_BASE_URL=https://api.cloudflare.com/client/v4/accounts/YOUR_ACCOUNT_ID/ai/v1
   LLM_MODEL=@cf/zai-org/glm-4.7-flash
   LLM_API_KEY=your-token
   ```

4. Start it. Caddy gets the `https` certificate by itself:

   ```bash
   docker compose -f docker-compose.site.yml up -d --build
   ```

So far this has run on a Mac only, without Caddy, and with a local model standing in
for the online one. A different model answers differently: run the evaluation with it
before trusting it.

### With Docker instead

Needs Docker and Ollama, but no Python. Ollama stays outside the container,
where it can use the graphics chip.

```bash
ollama pull qwen2.5:7b-instruct
cp data/samples/*.txt data/raw/
docker compose run --rm api python scripts/ingest.py
docker compose up
```

This runs the Streamlit page and the API, not the website. The page is on
`localhost:8501` and the API on `localhost:8001`, for this
computer only. The first start also downloads the two search models.

- **Nothing private is in the image.** It holds the code; documents, index and
  logs stay in `./data` on the computer.
- **It is slower on a Mac,** because containers cannot use its graphics chip:
  about 13 to 15 seconds for an answer, against 5 to 9 with `make ui`.
- **Use Docker or `make`, not both at once.** Reviews waiting for a decision are
  kept in a Docker volume, so each side lists only its own.
- On Linux, Ollama must accept connections from containers
  (`OLLAMA_HOST=0.0.0.0`, behind a firewall), and `./data` must be writable by
  user id 1000. Tested on a Mac only.

To use real documents, drop them in `data/raw/` and re-ingest. The
[CUAD dataset](https://zenodo.org/records/4595826) is free and ships with expert
clause annotations, which makes building a larger evaluation set much easier.

---

## How it works

Four decisions worth explaining, because that's where the engineering is:

**Structure-aware chunking.** Documents split on paragraph and numbered-clause
boundaries before being packed to a size budget, rather than cut at a fixed
width. A fixed-width split severs clauses in half and retrieval never recovers —
half a termination clause retrieved perfectly is still a wrong answer.
See `app/ingestion/chunk.py`.

**Hybrid retrieval with rank fusion.** Vector search catches meaning; BM25
catches exact terms like clause numbers that embeddings blur. Their scores aren't
on the same scale, so Reciprocal Rank Fusion merges by rank position rather than
averaging. A cross-encoder then reranks the survivors.

**Permissions enforced inside the search, not after it.** At ingest, each
document gets tags from `data/access.yaml`: the first matching rule wins, and a
file no rule matches is labelled `unlabelled`, which no role can see — a
forgotten rule hides a document instead of leaking it. Every search function
requires the user's tags, with no default, so forgetting them is an error
rather than a leak. The filter runs inside both searches, before the top
results are taken: filtering afterwards would let restricted chunks use up the
slots and leave a permitted user with too few results. The model only ever sees
passages the user may read. See `app/ingestion/access.py` and
`app/retrieval/store.py`.

**An agent that is free to look, not to act.** The LLM chooses what to search
and read, for up to 10 steps, with three read-only tools locked to the user's
permissions. Then ordinary Python takes over:

1. A checklist searches for any fact still missing.
2. Each fact must be proved by one sentence in a document it read, or it is
   marked "not found".
3. Python works out the dates and compares the terms with the limits in
   `data/renewal_policy.yaml`.
4. The LLM writes the drafts, and the agent stops until a person approves, edits
   or rejects each one.
5. Approved drafts are saved in `data/outbox/`, and every decision is logged.

See `app/agent/review.py` and `app/agent/facts.py`.

[docs/architecture.svg](docs/architecture.svg) shows how the parts fit together.

---

## API

```bash
curl -X POST localhost:8001/ask \
  -H 'Content-Type: application/json' \
  -d '{"question": "What is the notice period for termination?"}'
```

Add `-H 'X-User: hr'` to ask as a demo user from `data/users.yaml` (`guest`,
`hr`, `board` or `admin`), while login is off. No header means guest; an unknown user gets a 401.

With login on, requests need the session cookie from `POST /auth/login` instead.

| Request | Does |
|---|---|
| `POST /ask` | Answers a question, with its sources |
| `POST /search` | Finds passages, with no LLM |
| `GET /documents` | Lists what the current user may see |
| `POST /documents` | Adds a document (admins only, with login on) |
| `GET /users` | Lists the demo users (none with login on) |
| `GET /usage` | Counts your own questions and reviews for the last 30 days |
| `POST /reviews` | Starts a renewal review in the background |
| `GET /reviews`, `GET /reviews/{id}` | Lists your reviews, or shows one |
| `POST /reviews/{id}/decision` | Approves, edits or rejects its drafts |
| `/auth/...` | Sign up, log in and out, your account, and people (admins only) |
| `GET /health` | Says whether the app is ready |

The full list, with every field, is at `localhost:8001/docs`. One review runs at a
time, because a laptop runs one LLM; a second request gets a 409. Past a daily
limit, on the live site, the answer is a 429.

`POST /search` runs retrieval with no LLM. It's the first thing to check when an
answer looks wrong, because most bad answers are bad retrieval.

A repeated question is answered from memory (`"cached": true`): about 2 ms
instead of 5 to 9 seconds on a laptop. Answers are kept by question, permissions
and settings, so nobody gets one made from documents they may not see. Every
question is still logged. The last 200 are kept (`ANSWER_CACHE`, 0 turns it off),
in memory only, and a restart clears them.

`GET /health` says whether the app is ready, and if not, what to do about it:

| Answer | Meaning |
|---|---|
| 200 | Ready |
| 503 | Not ready: `problems` lists the fixes, such as "Run: make ingest" |

`/ask` also gives a 503 when the LLM fails, with the passages it had found. An
unexpected error is a 500 with a reference number. Its details go to
`data/logs/errors.log` on the server, never to the caller.

---

## Limitations

- Scanned PDFs are not OCR'd. An upload of one is refused with the reason, but
  ingest skips it without a warning, so check the document count it prints. None of the CUAD contracts used
  here need OCR, so it is deprioritised.
- Uploads are limited to 25 MB and 5,000 passages, one at a time, and cannot be
  undone on the website. Ingest has no fixed limit, but the longest contract
  tested is 96 pages.
- Table extraction is text-flow only; multi-column schedules lose structure.
- A chunk is labelled with the section it *starts* in, so a chunk spanning 12.2
  into 12.3 is cited as 12.2.
- With login off (the default), demo users are a switch: the API believes
  whatever user the caller names. Turn login on before anyone else can reach it.
- Email addresses are not verified, because that needs an email service. Check
  who somebody is before giving them more access. For the same reason there is
  no "forgot password" email: an admin resets it.
- The live site runs on one laptop, so it goes offline when that sleeps. Its daily
  limits start again when it is restarted, and one person with many accounts could
  use up the site's questions for the day.
- Google sign-in has been tested with simulated replies, not a real account.
- The audit log (`data/audit/audit.jsonl`, ignored by git) records questions,
  document names, and the email address of anyone whose access is changed, never
  passages or answers. Questions can still be sensitive, it is a
  plain file that its owner can edit, and it grows until someone rotates it.
- The error log (`data/logs/errors.log`, ignored by git) can quote document text,
  so treat it like the documents themselves.
- Vector search compares the question with every chunk, from a copy of the
  vectors in memory. That is about 0.5 ms for 7,606 chunks, but it grows with
  the corpus. A running API or interface must be restarted after `make ingest`, but not
  after an upload.
- Sample documents in `data/samples/` are synthetic, written for testing.
- Stage-1 scoping narrows each question to 3 contracts, so a question across
  many contracts ("which contracts have no liability cap?") would be answered
  from too few. Nothing here answers that kind of question well yet.
- The renewal agent misses about a third of the facts that real contracts state,
  and gets a few wrong. Read the quote beside each fact before relying on it, and
  check the contract for anything marked "not found".
- It only reads a first term given in months or years, not one in days.
- An amendment is recognised by its file name: "amend", and the same first two
  words as the contract.
- The benchmark is 98 contracts. Numbers above describe that corpus, not
  behaviour at much larger scale.

---

## Tools and languages

**Python 3.11+** for search, permissions, the agent and the API. **TypeScript**
for the website, which is built as plain files, so Python stays the only server.

| Layer | Tool |
|---|---|
| API | FastAPI · Uvicorn |
| Parsing | PyMuPDF · python-docx · BeautifulSoup |
| Embeddings | sentence-transformers — `bge-small-en-v1.5` |
| Vector store | ChromaDB |
| Keyword search | rank-bm25 |
| Reranking | `bge-reranker-base` cross-encoder |
| Generation | Ollama — `qwen2.5:7b-instruct`, or an online LLM |
| Agent | LangGraph · LangChain tools |
| Demo users, access rules, audit log | YAML and JSON Lines files |
| Accounts and sessions | SQLite |
| Website | Next.js · TypeScript · Tailwind CSS · shadcn/ui · Motion |
| Simpler interface | Streamlit |
| Testing | pytest (562 tests) · Vitest (80 tests) · custom evaluation harness |
| CI | GitHub Actions: tests only; the evaluations need the local LLM |
| Packaging | make · Docker |

Every tool is free and open source; all three models run locally. Total project
cost: zero.

---

## Project ownership

**Puneet Tulsiani** — product owner and sole developer.

[GitHub](https://github.com/puneett12) ·
[LinkedIn](https://linkedin.com/in/puneettulsiani)

Issues and suggestions welcome.

---

## Layout

```
app/
  ingestion/   parse.py, chunk.py, access.py       document → labelled chunks
               upload.py                           one new document into a running app
  retrieval/   embed.py, store.py, search.py       hybrid search + rerank
               glossary.py                         everyday words → contract terms (off)
  generation/  llm.py, answer.py, cache.py         grounded prompting, repeated questions
  agent/       tools.py, review.py                 read-only tools; the loop and its approval stop
               facts.py, assess.py, progress.py    evidence checks; dates and policy; saved reviews
  main.py                                          the API
  accounts.py, auth.py, google.py, users.py        login, access and demo users
  public.py, limits.py                             website and API on one address; daily limits
  audit.py, errors.py, health.py, config.py        logs, health check, settings
eval/          run_eval.py                         the evaluation harness
               questions*.yaml                     hand-written, CUAD, everyday, restricted
               build_*_questions.py                build the CUAD and everyday sets
               leak_check.py                       restricted documents, every user and search mode
               agent_eval.py                       the renewal agent, against renewal_answers*.yaml
               report.sh                           every evaluation, one command
scripts/       ingest.py
               public.py                           the version other people can use
web/           src/app, src/components, src/lib    the website; asks the API for everything
               tests/
ui/            streamlit_app.py, review_page.py    the simpler page
tests/                                             Python tests
docs/          architecture.svg, the logo and the screenshots
.github/       workflows/tests.yml                 tests on every push
Dockerfile, docker-compose.yml                     the Streamlit page and API in containers
data/access.yaml                                   who may see which document
data/users.yaml                                    demo users, and the kinds of access
data/renewal_policy.yaml                           the limits the agent checks against
data/samples/  six synthetic documents (four public, two restricted)
```

## Licence

Copyright © 2026 Puneet Tulsiani. All rights reserved.

The source is public so it can be read and reviewed. No licence is granted to
use, copy, modify or distribute it without written permission.
