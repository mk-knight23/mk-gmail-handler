# MK Gmail Handler — Documentation

Start here if you are new to this repo.

| Read this | If you want to… |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | understand how a recruiter email becomes a reply |
| [OPERATIONS.md](OPERATIONS.md) | run, pause, debug or restart the agent |
| [SECURITY.md](SECURITY.md) | know what is protected and how |
| [REPLY-PLAYBOOK.md](REPLY-PLAYBOOK.md) | know exactly what the agent writes, and why |
| [PRODUCT_FLOW.md](PRODUCT_FLOW.md) | see the product history and the current stage |
| [DISCOVERY.md](DISCOVERY.md) | see what the machine looked like before the build |
| [CHANGELOG.md](CHANGELOG.md) | see what changed, in order |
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
