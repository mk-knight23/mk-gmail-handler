# HR Outreach review pilot

Use standalone, private SQLite backups of HR Outreach v2 and Gmail Handler from the same candidate. Run `python -m gmail_handler.hr_review hr.sqlite handler.sqlite` in the installed Handler checkout. No network services, contact enrichment, sending or scheduling are involved.

This first pass checks address syntax and limits review to existing application-linked conversations due under the Handler's default follow-up timing. The pilot excludes unknown contacts, ambiguous matches, multiple senders, blocked addresses, bounced or pending deliveries and prior replies. A suggested review is not permission to send. Verify opt-outs, employer identity and recent activity against the live inbox before any follow-up. Output contains opaque references and hold counts. Keep it private.
