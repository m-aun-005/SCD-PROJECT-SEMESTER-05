# ADR-0001: Modular Layered Backend with Shared Contracts

- **Title**: Modular Layered Backend with Shared Contracts
- **Status**: Accepted
- **Context**: The system requires 14 modules (`M1`–`M14`), each deployable as its own Kubernetes container, while also running comfortably on an 8 GB WSL2 laptop during early development.
- **Options**:
  1. Monolithic single-file FastAPI app (violates layered architecture and containerization requirements).
  2. Separate copy-pasted schemas/models in all 14 folders (creates schema drift and duplicated logic).
  3. Clean layered modules under `services/` sharing a `services/common/` contract package (Pydantic schemas, config, logging, exceptions, SQLAlchemy models), with standalone entrypoints for independent services (e.g., `services/gateway/`, `services/verdict/`).
- **Decision**: Option 3 — layered architecture (`routes`, `services`, `repositories`, `models`, `schemas`, `core`) with shared schemas and independent service entrypoints.
- **Why**: Guarantees identical JSON validation across modules (`Project_Guide.pdf` §2), avoids code duplication, enables lightweight single-process local testing on 8 GB RAM, and packages cleanly into separate Docker images for Kubernetes.
- **Cost**: Requires copying `services/common` into each service image at Docker build time.
- **AI use**: Drafted by AI and structured around `Project_Guide.pdf` Sections 2–4.
