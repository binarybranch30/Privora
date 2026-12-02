# ReviewLoop Privacy Policy

Last updated: 2 November 2026

This Privacy Policy explains how ReviewLoop handles information when organisations and developers use the ReviewLoop pull-request reviewer, including the Git integrations, the command-line tool and the ReviewLoop web console (together, the "Service"). It applies to business customers who sign up for an organisation account and to the developers they invite.

## Who we are

ReviewLoop Software Ltd ("ReviewLoop", "we", "us") offers an AI pull-request reviewer that reads each change, flags security and quality issues and suggests fixes. ReviewLoop acts as a data processor for the source code and related material that customers send to the Service, and as a controller only for the limited account and billing details described below.

## Information we collect

We collect three categories of information.

**Customer Content.** This is the code, comments, file names, terminal output, chat prompts and generated suggestions that pass through the Service while you work. Customer Content belongs to you.

**Account information.** When an administrator creates an organisation, we collect names, work email addresses, organisation name, seat assignments and billing contact details.

**Service telemetry.** The extensions report technical events such as latency, error codes, extension version and whether a suggestion was accepted or dismissed. Telemetry does not include the text of your code or prompts.

## How we use customer content

We use Customer Content solely to provide the Service to you: to generate completions and answers, to show your recent history in the console, and to enforce the limits of your plan. We do not use Customer Content for advertising, profiling or any purpose unrelated to delivering the features you have enabled.

Account information is used to manage your subscription, send service announcements and respond to support requests. Telemetry helps us find slow regions, fix crashes and plan capacity.

## AI and model training

We do not use Customer Content to train or improve our machine learning models. This commitment applies to every plan, including free trials, and it covers both the code you send and the suggestions the Service returns to you.

The models that power ReviewLoop are prepared before release using licensed and publicly available material. When you send a request, the model reads your context, produces a suggestion and keeps nothing from it. Your code never becomes part of the model.

## Data retention

Customer Content is retained for seven (7) days so that we can investigate failed requests and abuse reports, after which it is deleted from our systems.

Enterprise customers may enable zero-retention mode, in which completion requests are discarded immediately after a suggestion is returned.

Account information remains available while your organisation is active and is removed when the organisation is closed, as described under Deletion requests.

## Sharing and subprocessors

We share Customer Content only with the subprocessors that host and operate the Service on our behalf, under written agreements that require them to protect it and use it for no other purpose.

We never share Customer Content with advertisers, data brokers or business partners. We do not sell Customer Content.

Our current subprocessors are:

- Cloud infrastructure: Example Cloud Platform, Inc.
- Model inference hosting: Example Compute GmbH
- Transactional email: Example Mail Services Ltd. (account information only)
- Payment processing: Example Payments Corp. (billing details only)

We publish changes to this list on our trust page and notify administrators who subscribe to updates.

If we receive a legally binding order to disclose Customer Content, we will redirect the requester to you where the law allows, and we will challenge requests that are overbroad.

## Human access to content

Our personnel do not access or review Customer Content, except where necessary to investigate abuse, respond to a security incident, or when you explicitly ask us to help with a support request.

Every such access is approved by a second engineer, recorded in an audit log, and limited to the specific request or incident involved. Administrators on the Enterprise plan can see these audit entries in the console.

## Data residency

Customers choose a processing region when they create an organisation. We currently offer the United States, the European Union and India. Customer Content is processed and stored only in the region you select. We do not transfer Customer Content out of the selected region except to the subprocessors listed above that operate within that region.

## Security

We encrypt Customer Content in transit using TLS 1.2 or higher and at rest using AES-256. Production systems are isolated per region, and administrative sign-in requires hardware security keys. We run continuous vulnerability scanning, commission independent penetration tests each year, and maintain a SOC 2 Type II report that customers can request under NDA.

## Deletion requests

Administrators can delete Customer Content for their organisation from the console at any time. They can also close the organisation, which removes account information and any remaining Customer Content. If you would like help, write to privacy@reviewloop.example and we will confirm completion in writing.

## Your choices and opt-outs

Administrators control which repositories and file types the extensions may read, and can exclude paths such as secrets directories or vendored code. Developers can pause ReviewLoop for a single file or workspace with one click. You may turn off optional product analytics in the extension settings, and you can unsubscribe from marketing email using the link in each message.

## Enterprise agreements

Enterprise customers may sign our Data Processing Addendum, which incorporates the commitments in this policy as contractual obligations and includes the EU Standard Contractual Clauses where relevant. If an Enterprise agreement conflicts with this policy, the agreement governs.

## Changes to this policy

If we make a material change to this policy, we will notify organisation administrators by email at least thirty (30) days before the change takes effect and post the new version on this page with an updated date. Earlier versions are available on request.

## Contact

Questions about this policy can be sent to our Data Protection Officer at privacy@reviewloop.example, or by post to ReviewLoop Software Ltd, 100 Example Street, Suite 400, San Francisco, CA, United States.
