# Squad Team

> podium-earnings-qa

## Coordinator

| Name | Role | Notes |
|------|------|-------|
| Squad | Coordinator | Routes work, enforces handoffs and reviewer gates. |

## Members

| Name | Role | Charter | Status |
|------|------|---------|--------|
| Lead | Lead / Architect | .squad/agents/lead/charter.md | 🏗️ Active |
| Backend | Backend Dev (incl. voice/realtime) | .squad/agents/backend/charter.md | 🔧 Active |
| Retrieval | Retrieval Engineer | .squad/agents/retrieval/charter.md | 🔎 Active |
| Frontend | Frontend Dev | .squad/agents/frontend/charter.md | ⚛️ Active |
| Infra | Infrastructure Engineer | .squad/agents/infra/charter.md | ⚙️ Active |
| Tester | Tester / Eval | .squad/agents/tester/charter.md | 🧪 Active |
| Security | Security Reviewer | .squad/agents/security/charter.md | 🔒 Active |
| Scribe | Durable Decision Merger | .squad/agents/scribe/charter.md | 📋 Silent |
| Ralph | Work Monitor | .squad/agents/ralph/charter.md | 🔄 Monitor |
| Rai | RAI Reviewer | .squad/agents/Rai/charter.md | 🛡️ RAI |
| Fact Checker | Fact Checker | .squad/agents/fact-checker/charter.md | 🔍 Verifier |

## Coding Agent

<!-- copilot-auto-assign: false -->

| Name | Role | Charter | Status |
|------|------|---------|--------|
| @copilot | Coding Agent | — | 🤖 Coding Agent |

### Capabilities

**🟢 Good fit — auto-route when enabled:**
- Bug fixes with clear reproduction steps
- Test coverage (adding missing tests, fixing flaky tests)
- Lint/format fixes and code style cleanup
- Dependency updates and version bumps
- Small isolated features with clear specs
- Boilerplate/scaffolding generation
- Documentation fixes and README updates

**🟡 Needs review — route to @copilot but flag for squad member PR review:**
- Medium features with clear specs and acceptance criteria
- Refactoring with existing test coverage
- API endpoint additions following established patterns
- Migration scripts with well-defined schemas

**🔴 Not suitable — route to squad member instead:**
- Architecture decisions and system design
- Multi-system integration requiring coordination
- Ambiguous requirements needing clarification
- Security-critical changes (auth, encryption, access control)
- Performance-critical paths requiring benchmarking
- Changes requiring cross-team discussion

## Project Context

- **Project:** podium-earnings-qa
- **Owner:** Rob McKenna
- **Description:** Podium — earnings-call executive preparation and live-call assist on Azure. Approved IR collateral (Contoso Health, fictional) is the only answer source.
- **Stack:** Python 3.12 / FastAPI / native WebSockets; vanilla HTML/CSS/JS (no npm); PostgreSQL + pgvector; Azure AI Search; Microsoft Foundry resource + project; App Service + Easy Auth; Terraform
- **Source of truth:** SQUAD_BOOTSTRAP.md (+ data/README.md, HANDS_ON_LAB.md, .github/copilot-instructions.md)
- **Created:** 2026-11-20
