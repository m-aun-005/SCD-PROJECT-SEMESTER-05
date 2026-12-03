# ADR-0004: Resumable runs executed by M3, with a switchable service mode

- **Title**: Runs are stored state machines that M3 executes in the background; modules talk in-process locally and over HTTP on Kubernetes
- **Status**: Accepted
- **Context**: The first version ran Validate inside the `POST /validate` request and never started Discover. Approving a budget or answering a question set the run to `running` but nothing resumed it, the live event stream only replayed finished events, and the gateway imported every agent directly even though each module must be its own container.
- **Options**:
  1. Keep agents inside the gateway request.
  2. Add a message broker (Celery/RabbitMQ) between gateway and workers.
  3. Persist every run (inputs, answers, approvals, evidence checkpoint) in Postgres; M3 executes it to its next stop (completed / awaiting_answer / awaiting_approval / failed). The gateway hands a run over with a background task (`SERVICE_MODE=inprocess`) or `POST /execute/{run_id}` to the orchestrator pod (`SERVICE_MODE=http`), and M3 calls M6/M7/M11/M12/M13 through one client layer that switches on the same setting.
- **Decision**: Option 3.
- **Why**: No extra infrastructure on an 8 GB laptop; the same executor code runs in tests, Compose and Kubernetes; pausing and resuming is just re-running with the stored answers, reusing the checkpointed evidence ("re-run only what changed"); live progress (U3) comes from events written after every step and an SSE endpoint that polls them.
- **Cost**: A run is lost if its pod dies mid-run (it stays `running`); acceptable for a course project, a broker would fix it. Postgres is shared by the gateway and the orchestrator.
- **AI use**: Drafted by AI (Claude Code); options and trade-offs reviewed by us.
