# VectorVault Data Processing Terms

Version 2.1, effective 1 September 2026

VectorVault provides managed search indexes: customers send documents, VectorVault splits them into passages, computes embeddings and answers search queries against them. These terms explain how we process the material customers send to the VectorVault console and API (together, the "Service"). They apply to every VectorVault business account.

## Who we are

VectorVault, Inc. ("VectorVault", "we", "us") is a Delaware corporation with offices in Austin, Texas. For the documents, passages, embeddings and queries that customers send to the Service, VectorVault is a service provider and processor acting only on the customer's instructions. We are a controller only for account and billing information.

## Information we collect

**Customer Content.** The documents you upload, the passages and embeddings we derive from them, index metadata you attach, and the search queries and results exchanged through the Service. Customer Content belongs to you.

**Account information.** Names and email addresses of users, organisation details, API key labels, plan and billing contacts.

**Operational metrics.** Counts of documents, index sizes, query latency and error rates. Operational metrics do not include the text of your documents or queries.

## How we use customer content

We use Customer Content solely to build your indexes, answer your queries and show you the state of your indexes in the console. We do not inspect Customer Content for advertising or analytics, and one customer's indexes are never searchable by another customer.

Account information is used to operate your subscription and contact you about the Service. Operational metrics help us size infrastructure and investigate faults.

## AI and model training

We do not use Customer Content to train or improve our AI models, including our embedding models. Documents, passages, embeddings and queries are never used as training data, on any plan.

Our embedding models are prepared before release using licensed and public-domain text. When you index a document, the model converts each passage into an embedding for your index alone and learns nothing from it.

## Data retention

Customer Content, including passages and embeddings, is retained for fourteen (14) days after it is indexed, and is then deleted. To keep a document searchable, your application sends it again before then.

Search queries and results are deleted within one (1) day after the response is returned. Account information is kept while your account is open.

## Sharing and subprocessors

We share Customer Content only with the subprocessors that host and operate the Service on our behalf, under written contracts that require them to protect it and to use it for no other purpose.

We never share Customer Content with advertisers, data brokers or business partners, and we do not sell Customer Content.

Our current subprocessors are:

- Cloud infrastructure and storage: Example Cloud Platform, Inc.
- GPU inference for embeddings: Example Compute GmbH
- Transactional email: Example Mail Services Ltd. (account information only)
- Payments: Example Payments Corp. (billing details only)

Changes to this list are posted on our trust page thirty (30) days before they take effect.

## Processing location

Each index lives in the region chosen when it is created: United States, European Union or India. Customer Content is processed and stored only in that region, and replicas stay within the same region.

## Human access to content

Our personnel do not access or view Customer Content, except where necessary to investigate abuse, respond to a security incident, or when you explicitly ask us to help with a support request.

Such access is limited to the index involved, approved by a second engineer, time-limited to four hours and recorded in an audit log available to account owners.

## Security

All Customer Content is encrypted in transit with TLS 1.2 or higher and at rest with AES-256 using per-index keys. Production access requires hardware security keys, and we hold a current SOC 2 Type II report.

## Deletion

Account owners can delete a single document, a whole index or the entire account from the console or the API at any time. Deleted documents are removed from search results immediately and from storage within one day. Write to privacy@vectorvault.example for written confirmation.

## Your choices and opt-outs

Account owners choose the region of each index, which API keys may write to it and which may only search. You can turn off optional console analytics in the account settings and unsubscribe from product email with the link in each message.

## Changes to these terms

We will give account owners at least thirty (30) days' notice by email of any material change and publish each new version on this page.

## Contact

Contact our privacy team at privacy@vectorvault.example, or write to VectorVault, Inc., 500 Example Avenue, Austin, TX, United States.
