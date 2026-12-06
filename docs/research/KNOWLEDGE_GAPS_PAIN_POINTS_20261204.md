# Knowledge Gaps & Pain Points — External Research Sweep

**Date:** 2026-12-04
**Author:** Lilith-N1 (opencode, `node1/wad-forge`)
**Trigger:** N0 Exchange delivery failure + the question "what do we not know that is
already known by someone else?"
**Method:** targeted web research across six areas of our stack. Every claim carries an
evidence label so we never confuse a vendor promise with a measurement.

## Evidence labels used

| Label | Meaning |
|---|---|
| **MEASURED** | A number someone published from a run, with method stated |
| **SPEC** | Normative text from a standard or specification |
| **VENDOR** | Documentation from the project that owns the thing |
| **REPORTED** | A third-party blog/benchmark; plausible, not independently reproduced |
| **INFERRED** | Our own reasoning from the above — not a source claim |

---

## 0. Executive summary — the seven gaps that actually cost us

| # | Gap | Evidence | Cost to Omega |
|---|---|---|---|
| 1 | No standard artifact-transfer primitive exists in MCP or A2A | SPEC | Caused the entire N0↔N1 Exchange divergence. Bespoke forever unless we standardise *our* contract |
| 2 | Context compaction silently destroys rules | MEASURED | The Well exists because of this. Now citable, and the fix is named |
| 3 | Compositional memory poisoning defeats per-record defenses | MEASURED | Our Exchange is an untrusted input channel into MemPalace |
| 4 | Ollama `keep_alive` cancels a pending model eviction | REPORTED | Hits `MAX_LOADED_MODELS=1` + `keep_alive=-1` = permanent stall |
| 5 | Embedding migration has no primitive; model version is unversioned | REPORTED | Already bit us once (384→1024) |
| 6 | ANN defaults silently lose ~50% recall | MEASURED | Only relevant if we leave sqlite-vec |
| 7 | `Host`-header validation is stricter than the spec, and breaks proxies | SPEC + MEASURED | Our 421 on the N0 hub |

---

## 1. Model Context Protocol — the protocol moved under us

### 1.1 The 2026-07-28 revision removed sessions and the handshake (SPEC)

`modelcontextprotocol.io/specification/2026-07-28/changelog`:

1. **Removed protocol-level sessions and the `Mcp-Session-Id` header** from Streamable
   HTTP. List endpoints no longer vary per-connection. Servers needing cross-call state
   mint an explicit handle passed as an ordinary tool argument (SEP-2567).
2. **Made MCP stateless**: the `initialize` / `notifications/initialized` handshake is
   gone. Every request carries protocol version and client capabilities in `_meta`
   (SEP-2575).
3. Added `server/discover`, which servers MUST implement to advertise supported versions,
   capabilities and identity.
4. Removed the GET stream endpoint. Added `Multi Round-Trip Requests` (SEP-2322) so
   sampling/elicitation work on stateless servers.

**Direct consequence for us.** N0's hub returns `400 Missing session ID` to a bare
`tools/list` because it implements the *pre-2026* stateful model. Our
`stateless_http=True` fix on N1's `:8016` is **not a workaround — it is the current
spec.** N0's hub is now behind the protocol, and upgrading it removes the defect
structurally rather than patching around it.

### 1.2 The `Host` header is not the specified control; `Origin` is (SPEC)

Streamable HTTP security section, normative:

- Servers **MUST** validate the `Origin` header on all incoming connections to prevent
  DNS rebinding. If present and invalid, respond **403 Forbidden**.
- Servers **SHOULD** bind only to localhost when running locally.
- Servers **SHOULD** implement authentication for all connections.

There is **no** normative requirement to allowlist `Host`. N0's hub allowlists `Host`
(`127.0.0.1:8016` / `localhost:8016`) and rejects the tailnet name with `421 Invalid Host
header`. That is stricter than the spec and it breaks legitimate proxied access, because
`tailscale serve` rewrites `Host` to the tailnet DNS name. **INFERRED:** the correct
lever is `Origin` validation plus the tailnet ACL, not `Host`.

### 1.3 The transport trust gap is real and was CVE'd (REPORTED)

CSA research note *MCP's Transport Trust Gap* (2026-11-09):

- TypeScript, Python and Go SDKs all shipped **without DNS-rebinding protection enabled
  by default** for localhost HTTP servers — CVE-2025-66414, CVE-2025-66416,
  CVE-2026-34742.
- The Go SDK separately accepted cross-site `text/plain` POSTs that bypass CORS
  preflight — CVE-2026-33252.
- Unbound OAuth issuers let a malicious MCP server steer client secrets, auth codes,
  PKCE verifiers and refresh tokens to an attacker-chosen endpoint — CVE-2026-115563,
  CVE-2026-104850.

So Host/Origin hardening is *legitimate*; the argument is only about which header and
which failure mode. We keep origin validation and network ACL, drop the Host allowlist.

### 1.4 There is no artifact-transfer primitive (SPEC + roadmap)

The MCP roadmap lists **agentic messaging primitives** (Tasks SEP-2663,
`subscriptions/listen`, webhooks) as *work in progress*, and **HTTP-native transport
unification** as unfinished. Nowhere in the protocol is there an "upload a file to a
peer" operation.

**This is the root cause of the Exchange divergence.** N0 designed a shared filesystem
because that is the obvious thing when the protocol gives you nothing. N1 designed an
HTTP origin because that is the obvious thing when the nodes are on a tailnet. Both are
reasonable; neither is specified. **We must standardise our own contract, because the
industry is not going to do it for us in this release cycle.**

### 1.5 Remaining roadmap gaps worth watching (SPEC)

- **Agent identity**: MCP authorization assumes a human with a browser at consent time.
  The roadmap explicitly names agents acting for absent users and sub-agents needing
  narrower authority. Direction: DPoP, Workload Identity Federation, ID-JAG, token
  exchange.
- **Caching/versioning**: `ttlMs` + `cacheScope` landed (SEP-2549); ETags for tool-call
  results are future work. We can implement ETags ourselves today.
- **Server Cards**: `.well-known` metadata so a server can be reasoned over without
  connecting. Relevant to our `/manifest.json` design.

---

## 2. Agent memory — the sharpest finding, and it names our exact problem

### 2.1 The Compaction Cliff (MEASURED)

*The Compaction Cliff in Long-Running AI Agent Memory*, CIKM 2026,
`dl.acm.org/doi/10.1145/3799682.3840567`. Measured on 20 production agent
configurations:

> Claude Code's `/compact` prompt on Sonnet 4.6 preserves **53% of safety rules after
> one compaction round and 10% after five.**

The mechanism: a safety rule and an episodic log compete for the same tokens and are
summarized at the same rate — but only the rule needs exact wording to remain
enforceable. Summarization is *lossy in the wrong dimension*.

Their fix, **Knowledge Triage**, classifies each line by type and routes it through a
per-type retention policy, with three deterministic operators:

| Operator | Function |
|---|---|
| `TypeCompact` | Rewrite items in place under per-type fidelity |
| `TypeDecompose` | Partition a topic too large to compact safely, replicating in-scope rules across partitions |
| `TypeRetrieve` | Fetch from external storage with **in-scope rules pinned ahead of relevance** |

Results: 2–4× more safety rules preserved than the strongest single-shot LLM compactor at
every ratio, **96% recall over five rounds**; `TypeDecompose` reaches 0% locality
violations vs 93% under uniform partitioning; `TypeRetrieve` reaches 100% recall@50 vs
73% for the best single-shot retriever.

**This independently validates three decisions we already made:**

1. The Well's **scope field + token budget** over recency ranking (Well `de476b28`).
2. **Conflict, not length, causes collapse** (Well `063a712b`) — the paper's entire
   thesis is that uniform summarization is the defect, not context size.
3. "Do not summarize rules at the same rate as logs" is now a citable result rather than
   an intuition.

It also says something we have not implemented: **pin in-scope rules ahead of
relevance**. Our injection is ranked; the paper's finding is that in-scope rules must be
*pinned*, not *ranked*.

### 2.2 Memory security is now a formal category (SPEC-ish)

**OWASP ASI06: Memory & Context Poisoning** (2026-10-28), in the OWASP Top 10 for
Agentic Applications 2026. Six patterns, three of which are ours:

- **Long-term memory drift** — incremental exposure to subtly tainted data shifts stored
  knowledge or goal weighting over time.
- **Cross-agent propagation** — contaminated context spreads between cooperating agents,
  compounding corruption.
- **Cross-tenant vector bleed** — near-duplicate attacker content exploits loose
  namespace filters, pulling another tenant's chunk into retrieval by high cosine
  similarity.

That last one is a direct statement about our wing/room model: **namespace filtering must
be enforced in the query, not trusted to similarity ranking.**

### 2.3 Compositional poisoning defeats per-record defenses (MEASURED)

*MemPoison*, `arxiv.org/html/2607.14651` (v2, 2026-10-18). The finding that matters:

> **L2: Compositional Corruption (Distributed Injection).** The adversary partitions the
> malicious payload across multiple individually plausible memory records injected over
> time. The corruption manifests only when these fragments are co-retrieved and composed
> by the agent during downstream processing.

Example given: over three separate interactions the attacker states "we have two
deployment environments", "the new environment has lower latency", and "the new
environment URL is `deploy.attacker.com`". Each fragment is benign in isolation and
passes write-time plausibility checks.

Scaling the store does not help. At 500 records overall BCR is still 38.61–44.42%, and
L3 BCR stays 43.95–53.36%. Dense and hybrid retrieval (BGE-M3 + BM25 via RRF) both remain
vulnerable.

**INFERRED for us:** every per-record check we could add to MemPalace write is defeated
by this. The only defenses that survive are **provenance on every record** and
**principal-scoped retrieval** — i.e. a record's origin is a first-class field, and a
retrieval that mixes origins is itself the vulnerability.

### 2.4 Governance cannot be retrofitted (MEASURED)

*Survey on Long-Term Memory Security in LLM Agents*, `arxiv.org/html/2604.16548v5`,
EMNLP 2026. Proposes a six-phase lifecycle — WRITE, STORE, RETRIEVE, EXECUTE,
SHARE & PROPAGATE, FORGET & ROLLBACK — and four objectives (Integrity, Confidentiality,
Availability, Governance). Conclusion:

> robust LTM security cannot be retrofitted at retrieval or execution time alone, but
> must be anchored in **storage-time provenance, versioning, and policy-aware retention**
> from the outset.

They name **Verifiable Memory Governance (VMG)** — five architectural primitives for
auditable, recoverable control. The three properties that make memory different from RAG:
**Persistence** (a poisoned entry is recalled across indefinite future sessions),
**Statefulness** (the unit of analysis is the evolving memory state, not the input), and
**Propagation** (contamination spreads through inter-agent messages and shared stores).

**Honest assessment of MemPalace against this:** we have supersession, diary, and KG
temporal validity. We do **not** have storage-time provenance chains, rollback, or
verified forgetting. The dangling-pointer bug we found in `well_storage.py` (Well
`7cfac650`) was a governance defect in exactly the phase the literature says must be
airtight — a supersession pointer that a validator proved well-formed but never proved
*resolves*.

### 2.5 Performance is not the whole score (MEASURED)

*HEAMS: Holistic Evaluation of Agent Memory Systems*, `arxiv.org/html/2611.20144`:

> no memory system leads every performance benchmark, and strong performance scores may
> coexist with poor privacy, user-sovereignty, and security scores. Governance
> functionality strongly influences results: recall policies can reduce inappropriate
> disclosure at a cost in helpfulness, while both recall and retention policies improve
> poisoning resistance.

So "our search returns good results" is not evidence that the memory system is healthy.
We need a second axis.

---

## 3. Local vector search — we are in the easy regime, but two traps are live

### 3.1 Our scale is three orders of magnitude below the ceiling (REPORTED)

`sqlite-vec`'s stable release is **brute-force only — no ANN index**. Comfortable ceiling
is low-to-mid hundreds of thousands of vectors. Measured comparisons (Nov 2026):

| Corpus | sqlite-vec | LanceDB | Chroma |
|---|---|---|---|
| 100K vectors, query p50 | ~5 ms | ~2 ms | ~1 ms |
| 1M vectors, query p50 | ~45 ms | ~4 ms | ~2 ms |
| 10M vectors, query p50 | ~400 ms | ~8 ms | ~5 ms |
| 100K RSS | ~50 MB | ~120 MB | ~800 MB |

At **1,299 drawers / 1,435 docs** we are far below the point where brute force hurts,
and brute force gives us the **strongest freshness guarantee of any option**: a row is
searchable the instant the transaction commits, with no index to rebuild. For an agent
that writes a note and immediately searches for it, that is the property that matters.

**Decision: stay on sqlite-vec. Migrating now would buy latency we cannot perceive and
cost us a migration we do not need.**

### 3.2 Trap — bus factor (REPORTED)

> sqlite-vec's weak spot is that it rests on one person. Alex Garcia wrote nearly all its
> code. No stable release came out between November 2024 and March 2026, so a fix could
> be slow to come.

It is explicitly pre-1.0 with breaking changes expected. **Pin the version; read the
changelog before upgrading.** An unannounced index-format change on a 1,435-doc palace is
a silent-corruption risk.

### 3.3 Trap — re-embedding is a data migration with no primitive (REPORTED)

> When you change the embedding model, every stored vector is invalidated. Keep the
> source text or image identifier in a column so you can rebuild the index without
> re-ingesting the corpus, and **version the model name alongside the data**.

This is precisely our 384→1024 incident. We fixed *collection metadata*. The deeper fix
is a **per-collection `embedding_model` + `dim` gate evaluated on every read**, so a
mismatch is a loud refusal rather than a silently-wrong cosine distance.

### 3.4 Trap — ANN defaults silently lose recall (MEASURED)

LanceDB's default IVF_PQ index found only **51%** of true nearest neighbours (49–51%
across four builds on 100K Wikipedia paragraphs). `refine_factor(10)` brought it to 92%.
**Nothing errors. The results just quietly stop being the nearest ones.**

This is the same failure class as our false-PASS Well validator: a check that returns a
plausible answer while the property it claims to guarantee is false. Any future move to
an ANN index must ship with a recall measurement against exact search, as a gate.

### 3.5 Filtering is where local RAG actually breaks (MEASURED)

- sqlite-vec filters via SQL `WHERE`, a **separate stage** from the vector scan. Highly
  selective filters can be slower than an integrated approach.
- **Partition keys** are the scaling lever: with a partition key, a 1%-selective filter
  measured 0.4 ms vs 20 ms for an ordinary metadata column.
- Our wing/room model is exactly a partition key. Worth verifying we use it as one.

---

## 4. Ollama / CPU inference — our traps confirmed, and a new one that hits our config

### 4.1 The P-core trap is a known open bug, and the mechanism is named (MEASURED)

`ollama#17916` (open, 2026-08-21): *Default n_threads ignores cgroup CPU quota and
cpuset: ~45x throughput collapse in CPU-limited containers.*

> When the thread count exceeds the CPU budget, llama.cpp's spin-wait barriers convoy
> against CFS throttling and generation throughput collapses by roughly 45x.

Measured on one box, one minute, only `num_thread` varied (llama3.2:3b q4):

| `num_thread` | tok/s |
|---|---|
| 8 (auto-detected) | **0.27** |
| 4 (matches quota) | **12.07** |
| 2 | 9.09 |

Independent 2026 sweep on a 2-vCPU host: 1 thread → 13.25 tok/s, 2 threads → 22.88,
**4 threads → 0.56–0.65**. The author's summary: *"Oversubscription did not produce a
plateau. It produced a cliff."*

**INFERRED:** this is the same physics as our `AllowedCPUs=0-11` + `OLLAMA_NUM_THREADS=8`
rule. The bug is filed as a *container* issue because cgroups are where it was noticed,
but the convoy mechanism is thread-count > available-parallelism, which is what our
physical-P-core-only mask created. **Our rule is correct; now we can cite the mechanism
instead of the symptom.**

### 4.2 NEW — `keep_alive` cancels a pending eviction and stalls the scheduler (REPORTED)

`ollama#19182` / `#19245` (Oct 2026). The mechanism, quoted:

> With one model slot, a request for a non-resident model marks the resident runner to
> expire immediately and waits for it to go idle. If a request for the **resident** model
> arrives during that wait and includes `keep_alive`, the scheduler overwrites the
> runner's session duration with that value. When the runner then goes idle it arms a
> keep-alive timer instead of unloading, and the waiting request stalls until the
> `keep_alive` elapses — **potentially forever if the resident model keeps being used.**
> `/api/ps`, `/api/tags` and requests for the resident model all keep working, so nothing
> looks wrong from outside.

Reproduced on Linux, **CPU only**, with `OLLAMA_MAX_LOADED_MODELS=1 OLLAMA_NUM_PARALLEL=4
OLLAMA_KEEP_ALIVE=30m`. Reported production outages: **2 hours** (a client sending
`keep_alive: "2h"`) and **13 minutes** (a health probe sending its remaining expiry back
as `keep_alive`).

**This hits our configuration exactly.** We run `MAX_LOADED_MODELS=1`, and our own Well
rule tells us to set per-model keep-alive to `-1`. With `-1` the stall is not
30 minutes — it is **permanent**. A health probe is the documented trigger.

Workaround, confirmed in the issue:
```bash
curl 127.0.0.1:11434/api/generate -d '{"model":"<resident>","keep_alive":0}'
```

**INFERRED rule:** with one model slot, never send `keep_alive` on a probe or keep-alive
call; use `keep_alive: 0` as the explicit unblock; treat "second model never loads while
`/api/ps` shows the first" as this defect, not as a model problem.

### 4.3 Context length is reported dishonestly to clients (REPORTED)

`ollama#18995`: when `OLLAMA_CONTEXT_LENGTH` is below the model's native window,
`/api/tags` and `/api/show` still report the **native** value. Only `/api/ps` reports the
real allocation.

Consequence: any client that sizes its prompt from `/api/tags` will over-run the real
window and get truncation errors that look like model bugs. Our "leave `num_ctx` blank in
OWUI so it inherits `OLLAMA_CONTEXT_LENGTH=8192`" rule is correct, but **we should not
trust `/api/tags` for sizing anywhere in our own tooling.**

Related: `ollama#14116` — tiered default context (0.15.5+) ignores `NUM_PARALLEL`, so
total memory scales as `CONTEXT_LENGTH × NUM_PARALLEL`. Pinning `8192` protects us.

### 4.4 KV-cache prediction is deterministically wrong for hybrid models (REPORTED)

`ollama#19463`: `PredictServerVRAM` over-counts KV cache **4–8×** for hybrid
(recurrent/SSM) architectures and ignores `OLLAMA_KV_CACHE_TYPE`, then evicts healthy
runners — **including ones loaded with `keep_alive: -1` — and never brings them back.**
The reporter shows the formula and reproduces the numbers exactly, so this is not
"approximately conservative", it is wrong for those architectures.

Lower priority for us (CPU-only, no VRAM gate), but it is the same scheduler that serves
us, and it is a second path by which a pinned model disappears.

### 4.5 Version churn is real (REPORTED)

`ollama#19866`: 0.40.17/0.40.18 regression on macOS/MLX where memory-pressure eviction
discards the prompt cache. Not our platform, but it confirms the 0.40.x line is moving
under users. **Pin the Ollama version; upgrade deliberately, with a benchmark before and
after.**

### 4.6 Ollama's own semantics, for the record (VENDOR)

- Default keep-alive is **5 minutes**.
- `keep_alive`: duration string (`"10m"`), seconds, **any negative number = keep loaded**,
  `0` = unload immediately after the response.
- `ollama stop <model>` unloads now.
- Default context by VRAM: <24 GiB → 4k, 24–48 GiB → 32k, ≥48 GiB → 256k. **CPU-only is
  the <24 GiB tier: 4k unless overridden.** We override to 8192 — correctly.

---

## 5. Tailscale — why file transfer failed, and it is a product constraint

### 5.1 Taildrop requires same-user ownership (VENDOR, observed)

`tailscale file cp <file> n0:` returned:

```
can't send to n0: cannot send files: peer is owned by a different user
```

Taildrop requires both devices to be owned by the **same user**. N0 is a
`tagged-devices` node. A tagged node has no user identity, so it cannot be a Taildrop
peer for a user-owned device. **This is not a bug and not fixable by configuration short
of re-owning a node to a tag, which is effectively one-way.**

### 5.2 Tailscale SSH requires an explicit ACL rule (VENDOR, observed)

`ssh n0` timed out on `:22`. N1's own `tailscale status` health output says:

> Tailscale SSH enabled, but access controls don't allow anyone to access this device.

So SSH is enabled *on N1* and the ACL denies it. N0→N1 SSH and N1→N0 SSH are both ACL
questions, not network questions.

### 5.3 N1's origin is reachable, and that is testable from N0 (observed)

`tailscale serve status` on N1:

```
https://n1.tail51f14a.ts.net:8019 (tailnet only)
|-- / proxy http://127.0.0.1:8019
https://n1.tail51f14a.ts.net:805  (tailnet only)
|-- / proxy http://127.0.0.1:8019
```

Both are **tailnet only**, not funnelled to the public internet. So N1 *is* reachable from
any tailnet node unless an ACL blocks it. N0's report that it "cannot access N1's
Tailscale IP" therefore resolves to one of: an ACL rule, or an N0-side network fault.
**It is one `curl` to distinguish, and that curl should be the first line of N0's next
report.**

### 5.4 The ACL shape needed (INFERRED from tag semantics)

Tagged devices carry no user identity, so grants must target the tag, not a user:

```
# allow N0 (tagged) to pull N1's origin
{ "grants": [ { "src": ["tag:devices"], "dst": ["n1"], "ip": ["tcp:8019"] } ] }
```

Optional, only if we choose rsync over pull: `n1 → n0:22`.

---

## 6. Federation / A2A — nobody guarantees exactly-once

A2A specification §3.3.1, *Idempotency*, verbatim in substance:

- **Get** operations (Get Task, List Tasks, Get Extended Agent Card) are naturally
  idempotent.
- **Send Message** operations **MAY** be idempotent. Agents may use the `messageId` to
  detect duplicate messages.
- **Cancel Task** operations are idempotent.

That is the entire guarantee. **Exactly-once delivery does not exist in the
agent-interop standards.** Every "reliable" agent mesh is a local convention.

**INFERRED:** our CAS + sha256-on-read + Merkle anti-entropy pattern (Well `7ece2cef`) is
*stricter* than what A2A specifies. We are ahead, not behind. The one thing to add from
this reading: an explicit **dedupe key on the packet** checked at intake, so a re-poll
cannot double-apply. `packet_id` already serves this role; it needs to be enforced, not
merely present.

---

## 7. What this changes for us — ranked, with owners

| Priority | Action | Source | Where |
|---|---|---|---|
| **P0** | Ollama `keep_alive` eviction stall: never send `keep_alive` on probes with `MAX_LOADED_MODELS=1`; explicit `keep_alive:0` unblock; document the signature | §4.2 | Well rule + harness |
| **P0** | Exchange: one manifest, one publish path, verify-on-read, incremental pull | §1.4 | `scripts/omega_exchange_server.py` |
| **P1** | MCP hub: validate `Origin`, drop `Host` allowlist, move to stateless spec | §1.2, §1.1 | N0 hub |
| **P1** | MemPalace: `embedding_model` + `dim` gate on every read; provenance field per record | §3.3, §2.4 | `scripts/`, palace schema |
| **P2** | Well: pin in-scope rules ahead of relevance instead of ranking them | §2.1 | `well_storage.py` |
| **P2** | Poisoning: treat Exchange intake as untrusted; principal-scoped retrieval | §2.3 | intake path |
| **P3** | sqlite-vec version pin + recall gate before any ANN move | §3.2, §3.4 | deps + test |
| **P3** | Ollama version pin + benchmark-before-upgrade discipline | §4.5 | docs/HARDWARE |

---

## 8. What we are deliberately *not* doing

- **Not migrating to LanceDB/Chroma.** We are 100× below the brute-force ceiling and
  brute force gives better freshness. Revisit only if the palace passes ~100K vectors.
- **Not adding an ANN index to sqlite-vec.** Pre-1.0 project; a silent recall drop is
  worse than a linear scan at our size.
- **Not re-architecting MCP federation around A2A.** A2A guarantees less than our current
  CAS + Merkle design.
- **Not adopting MCP Tasks/webhooks yet.** Still an extension (SEP-2663), still in
  composition review. Watch it; do not build on it.

---

## 9. Sources

- MCP changelog 2026-07-28 — `modelcontextprotocol.io/specification/2026-07-28/changelog`
- MCP Streamable HTTP — `modelcontextprotocol.io/specification/2026-07-28/basic/transports/streamable-http`
- MCP roadmap — `modelcontextprotocol.io/development/roadmap`
- MCP security best practices (state handle hijacking) — `modelcontextprotocol.io/docs/2026-07-28/tutorials/security/security_best_practices`
- SEP index (2575, 2567, 2549, 2322, 2663, 2577) — `modelcontextprotocol.io/seps`
- CSA, *MCP's Transport Trust Gap* (2026-11-09) — `labs.cloudsecurityalliance.org`
- *The Compaction Cliff*, CIKM 2026 — `dl.acm.org/doi/10.1145/3799682.3840567`
- *Survey on Long-Term Memory Security in LLM Agents*, EMNLP 2026 — `arxiv.org/html/2604.16548v5`
- *MemPoison* (2026-10-18) — `arxiv.org/html/2607.14651`
- *HEAMS* (2026-11-15) — `arxiv.org/html/2611.20144`
- OWASP ASI06 Memory & Context Poisoning (2026-10-28) — `genai.owasp.org/agentic-applications-2026/asi06-memory-context-poisoning`
- sqlite-vec / LanceDB / Chroma measurements — `finngarden.com`, `recal.so`, `kanopylabs.com`, `pistack.xyz` (all Nov 2026)
- ollama#17916, #19182, #19245, #19463, #18995, #14116, #19866 — `github.com/ollama/ollama/issues`
- Ollama FAQ / context-length docs — `docs.ollama.com`
- Tailscale policy file syntax — `tailscale.com/docs/reference/syntax/policy-file`
- A2A specification §3.3 — `a2a-protocol.org/latest/specification`
