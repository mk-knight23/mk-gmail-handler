# MK Gmail Handler — Documentation

Start here if you are new to this repo.

| Read this | If you want to… |
|---|---|
| [PRODUCT_BOUNDARIES.md](PRODUCT_BOUNDARIES.md) | the product boundary contract with MK AutoApply |
| [ARCHITECTURE.md](ARCHITECTURE.md) | understand how a recruiter email becomes a reply |
| [OPERATIONS.md](OPERATIONS.md) | run, pause, debug or restart the agent |
| [SECURITY.md](../SECURITY.md) | know what is protected and how |
| [CHANGELOG.md](../CHANGELOG.md) | what changed in each release |
| [ROADMAP.md](ROADMAP.md) | what's next |
| [RELEASE_PROCESS.md](RELEASE_PROCESS.md) | how releases are cut and versioned |
| [REPLY-PLAYBOOK.md](REPLY-PLAYBOOK.md) | know exactly what the agent writes, and why |
| [RESEARCH.md](RESEARCH.md) | research findings → product changes |
| [RESEARCH_GITHUB.md](RESEARCH_GITHUB.md) | 10 similar GitHub repos — what they do better |
| [HISTORY.md](HISTORY.md) | product history, discovery notes and changelog |
| [scripts/README.md](../scripts/README.md) | find the right script for a job |

## One-paragraph summary

MK Gmail Handler watches a Gmail inbox. Every message is classified into one of
24 recruitment categories, matched to the job application it belongs to, and
answered from a verified knowledge base — with the right resume attached and a
concrete next step (usually an interview slot). Anything sensitive (salary,
offers, unknown facts) is escalated to the human instead of answered. The
result is a sorted mailbox, professional replies within minutes, and a full
audit trail.

## The two commands you will use most

```bash
./.venv/bin/python mk_gmail_handler.py check      # is everything healthy?
./.venv/bin/python mk_gmail_handler.py simulate   # full offline dry run
```
