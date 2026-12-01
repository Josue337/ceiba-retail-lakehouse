# Contributing

## Workflow

1. Synchronize the main branch.
2. Create a feature branch.
3. Implement the assigned task.
4. Run the corresponding tests.
5. Review the changes.
6. Create a Conventional Commit.
7. Push the feature branch.
8. Open a Pull Request.
9. Request a review.
10. Merge approved changes.

## Branch naming

- feat/infrastructure
- feat/historical-ingestion
- feat/bronze-pipeline
- feat/silver-pipeline
- feat/gold-model
- feat/dashboard-prototype
- feat/serverless-api
- fix/description
- docs/description

## Commit conventions

- feat: new functionality
- fix: bug correction
- docs: documentation
- test: automated tests
- refactor: internal restructuring
- chore: maintenance
- ci: continuous integration

## Rules

- Do not commit directly to main.
- Do not commit credentials or original datasets.
- Do not overwrite another member's work.
- Keep Pull Requests focused.
- Each member must author their own contributions.
- Coordinate changes to shared dependencies.
- Document relevant architectural decisions.

## Team coordination

- Josue leads Cloud Engineering and DevOps; Juan David Guzman Perez leads Data
  Engineering and Full Stack implementation. See
  `docs/architecture/team-responsibilities.md` for the responsibility matrix.
- Agree on Bronze-to-Silver, Gold-to-Neon DW, and API contracts before
  implementation crosses ownership boundaries.
- Josue provisions and deploys cloud resources; Juan supplies and validates
  application and transformation artifacts. Coordinate deployment readiness,
  IAM needs, interfaces, and rollback steps in the focused Pull Request.
- Keep operational evidence distinct from code review: a merged PR confirms
  integration, while deployment and data reconciliation require their own
  recorded evidence.
- Preserve Luis Vanegas's historical authorship and contributions. Do not
  infer or report access revocation without verification.

## Quality checks

    uv run ruff check .
    uv run ruff format --check .
    uv run pytest
