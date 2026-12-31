# Gmail read-only setup
Gmail OAuth is not enabled in this release. For the next integration: enable Gmail API in Google Cloud, configure OAuth consent, create an OAuth client, request only `gmail.readonly`, store refresh tokens encrypted, add a deduplicating sync worker and human review queue. Never send, archive, delete or label messages without a separate explicit approval workflow.
