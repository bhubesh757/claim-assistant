# Vehicle damage claim assistant: design (AI SDLC)

Status: **draft for your approval**. Nothing is built yet.

![End-to-end architecture](claim-assistant-architecture.png)

## 0. Intent

**Why:** a portfolio project that shows the full ML lifecycle, computer vision, RAG and production deployment. (This is my reading of your goal.)

**What it does:** an adjuster uploads car photos and a policy number. The system finds the damage, rates severity, retrieves the matching policy clauses and drafts a claim note. A person approves, edits or rejects it.

| Goals | Non-goals | Anti-goals (failure even if it runs) |
|---|---|---|
| Detect, segment and classify damage | Repair cost estimation | Approving or paying a claim automatically |
| Cite a policy clause for each finding | Fraud detection | A note that cites a clause that doesn't exist |
| Reproducible training and evaluation | Real customer data | Reporting "no damage" when the model is unsure |
| GitOps deployment | Scale or high availability | Metrics you can't reproduce |

**Constraints:** Mac with 8 GB RAM (no local training); free cloud GPU for training; nova for services; keep AWS cost low.

## Approaches considered

| Approach | Trade-off | Verdict |
|---|---|---|
| Multimodal LLM reads the photo and writes the note | Fast to build, but shows no PyTorch, segmentation or lifecycle work | Rejected |
| **Own vision models + RAG + fixed pipeline** | More work; each stage can be measured | **Recommended** |
| Same, run by a multi-step agent framework | Shows orchestration; adds failure modes to steps that never change | Later, if a role needs LangGraph |

## The AI SDLC cycle

```mermaid
flowchart LR
  P1[1 Scope] --> P2[2 Data] --> P3[3 Model] --> P4[4 Evaluate]
  P4 -->|pass| P5[5 RAG and LLM] --> P6[6 Integrate] --> P7[7 Deploy] --> P8[8 Monitor]
  P4 -->|fail| P2
  P8 -->|reviewed corrections| P2
```

A phase is finished only when its exit gate passes. Build in this order.

| Phase | Work | Deliverable | Exit gate |
|---|---|---|---|
| 1 Scope | Fix damage classes, severity rubric, statuses | `docs/requirements.md` | Severity rubric written with examples |
| 2 Data | Request access, clean, deduplicate, split, label severity, version with DVC | Data card, split manifest | No near-duplicate images across splits; licence recorded per source |
| 3 Model | Baseline Mask R-CNN, then tune; EfficientNet-B0 severity | Training scripts, MLflow runs | A run can be repeated from commit + data version |
| 4 Evaluate | Frozen test set, per-class results, error analysis | Model card | Targets in section 3 met |
| 5 RAG and LLM | Sample policy, clause chunking, hybrid search, rerank, structured output | `rag/`, 50-question eval set | Retrieval and grounding targets met |
| 6 Integrate | API, queue, worker, database, review page | Docker Compose stack | One claim runs end to end; failure tests pass |
| 7 Deploy | GitHub Actions, ECR, k3s, ArgoCD | Manifests | Deploy and rollback both done from Git |
| 8 Monitor | Metrics, traces, alerts, feedback capture | Grafana dashboard, runbook | A forced failure raises an alert |

## 1. Components

```mermaid
C4Context
  title System context
  Person(adj, "Adjuster", "Uploads photos, decides")
  System(sys, "Claim assistant", "Drafts claim notes")
  System_Ext(llm, "LLM", "Claude API or local model")
  System_Ext(aws, "AWS", "S3, ECR, CloudWatch")
  Rel(adj, sys, "uses")
  Rel(sys, llm, "drafts notes")
  Rel(sys, aws, "stores, heartbeats")
```

```mermaid
flowchart LR
  UI[Review page] --> API[FastAPI]
  API --> PG[(Postgres)]
  API --> S3[(S3)]
  API --> MQ[[RabbitMQ]]
  MQ --> W[Worker: vision, RAG, validation]
  W --> S3
  W --> QD[(Qdrant)]
  W --> LLM[LLM]
  W --> PG
  REG[(MLflow registry)] --> W
```

| Component | Responsibility | May write |
|---|---|---|
| API | Validate uploads, blur faces and plates, record the human decision | S3 photos, claim status |
| Worker | Run models, retrieve clauses, call the LLM, validate output | findings, drafts, processing status, masks |
| Qdrant | Policy clause index | written only by the ingest script |
| LLM | Draft text from findings and clauses | nothing |
| MLflow | Track runs and hold model versions | its own store |

## 2. Data

| Source | Use | Terms to respect |
|---|---|---|
| [CarDD](https://cardd-ustc.github.io): 4,000 images, 6 damage classes, masks | Main training set | [Licence](https://cardd-ustc.github.io/docs/CarDD_license.pdf): research use needs prior consent; commercial use needs authorisation; no redistribution |
| Roboflow Universe sets marked CC BY 4.0 | Start work while waiting for CarDD | Attribute; check label quality and where the images came from |
| Policy wording you write yourself | RAG corpus | Label it fictional |

- Request CarDD access first, since it can block phase 2.
- Keep dataset images out of your public repo.
- CarDD's classes don't include severity. Write a rubric and label a few hundred crops yourself.
- Split so that photos of the same car stay on one side.

## 3. Evaluation targets

These are starting targets I chose. Reset them after your first baseline.

| Stage | Metric | Release gate |
|---|---|---|
| Detection and segmentation | box and mask mAP, per class | No class drops more than 0.02 from the current version |
| Severity | macro-F1, confusion matrix | at least 0.70; few severe-rated-as-minor cases |
| Retrieval | hit@5 on 50 questions | at least 0.90 |
| Draft note | every cited clause exists and supports the finding | 100% exist (code check); at least 95% support (manual review) |
| System | time per claim, failure rate | measured and reported |

## 4. Sequences

```mermaid
sequenceDiagram
  actor A as Adjuster
  participant API
  participant Q as RabbitMQ
  participant W as Worker
  participant V as Qdrant
  participant L as LLM
  participant DB as Postgres
  A->>API: POST /claims (photos, policy no.)
  API->>DB: claim = RECEIVED
  API->>Q: publish claim_id
  API-->>A: 202 claim_id
  Q->>W: deliver
  W->>W: detect, segment, classify
  W->>DB: findings
  W->>V: search clauses (policy version)
  V-->>W: top 5
  W->>L: findings + clauses
  L-->>W: JSON draft
  W->>W: validate schema and clause ids
  W->>DB: draft, claim = DRAFT
  W->>Q: ack
  A->>API: approve / edit / reject
  API->>DB: decision
```

```mermaid
sequenceDiagram
  participant Q as RabbitMQ
  participant W as Worker
  participant L as LLM
  participant DB as Postgres
  Q->>W: deliver claim_id
  alt worker crashes
    Q->>W: redeliver, up to 3 tries
    Q->>Q: dead-letter
  else LLM times out or output is invalid
    W->>L: one bounded retry
    W->>DB: claim = NEEDS_REVIEW with reason
    W->>Q: ack
  end
```

A small dead-letter consumer in the worker marks those claims `FAILED`.

## 5. Data model and states

```mermaid
erDiagram
  CLAIM ||--|{ PHOTO : has
  PHOTO ||--o{ FINDING : yields
  CLAIM ||--o{ DRAFT : has
  DRAFT ||--o| DECISION : receives
  CLAIM { uuid id string policy_no string policy_version string status }
  PHOTO { uuid id string s3_key string sha256 }
  FINDING { uuid id string damage_class float score string severity string mask_key string model_version }
  DRAFT { uuid id json body json clause_ids string model_version string prompt_version }
  DECISION { uuid id string action json edits string user_id datetime at }
```

```mermaid
stateDiagram-v2
  [*] --> RECEIVED
  RECEIVED --> PROCESSING
  PROCESSING --> DRAFT
  PROCESSING --> NEEDS_PHOTO
  PROCESSING --> NEEDS_REVIEW
  PROCESSING --> FAILED
  DRAFT --> APPROVED : person
  DRAFT --> REJECTED : person
  NEEDS_REVIEW --> APPROVED : person
  NEEDS_REVIEW --> REJECTED : person
```

## 6. API

| Endpoint | Purpose | Role |
|---|---|---|
| `POST /claims` | Create claim with photos | adjuster |
| `GET /claims/{id}` | Status, findings, draft, clauses | adjuster |
| `POST /claims/{id}/decision` | Approve, edit, reject | adjuster |
| `GET /healthz`, `GET /readyz` | Probes | cluster |

## 7. Security and safety

- Log in before any claim endpoint. Keep the service off the public internet.
- Check file type by content, limit size, strip EXIF data.
- Treat policy text and LLM output as untrusted data. The LLM has no tools.
- One credential per service, held in Kubernetes Secrets, never in Git.
- **Idempotency:** unique key on (claim_id, model_version) for drafts; the decision endpoint rejects a claim already decided.

## 8. Observability

Starting objectives: 95% of claims reach a final processing state within 5 minutes; no claim stays in PROCESSING for more than 10 minutes.

Track queue depth and age, time per stage, dead-letter count, low-score rate and adjuster override rate. Trace each claim with model version, prompt version and retrieved clause ids.

## 9. Repository layout

```
claim-assistant/
  api/  worker/  rag/  web/
  ml/{data,train,eval}/
  deploy/{compose,k8s,argocd}/
  tests/  docs/  .github/workflows/
```

## 10. Rollout

1. Local Docker Compose with a pretrained model and stub findings, to prove the pipeline.
2. Your trained model behind the same interface.
3. RAG and draft note.
4. k3s with ArgoCD.
5. Monitoring and the feedback loop.

## 11. Risks and open items

| Risk or question | Plan |
|---|---|
| CarDD consent is slow or refused | Continue with CC BY 4.0 sets and say so in the model card |
| nova's RAM is unknown to me | Check with `free -h`; if it is tight, use Docker Compose or one EC2 instance |
| CPU inference is slow | The queue makes it asynchronous; measure before optimising |
| ECR logins expire, which k3s must handle | Add a token refresh job, or use GitHub's container registry |
| GitHub CI has no GPU | CI runs a small smoke eval; the full gate runs where you train |
| LLM API costs money | Keep the model behind one interface so a local model can replace it |
| Face and plate blurring needs its own pretrained detector | Pick one in phase 6 and check its licence; until then use only public or your own test photos |
| Reusing RAGForge | Open: check its code before writing `rag/` |
