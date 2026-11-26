# Project Status

The goal is a single-host ticket workflow with AI triage, read-only order verification, and urgent alerts. The current requirements and decisions are linked from the [documentation index](README.md).

The repository contains the documentation and component skeleton. The MVP specification defines the shared contract and acceptance criteria. Implementation, runtime entry points, and automated checks are pending.

The first implementation outcome is a customer submission that remains available when analysis fails and can be retrieved with the ticket number and email. The backend owner delivers durable submission and lookup, including submission replay protection and the public response contract. The frontend and integration owner delivers the customer flow and verifies it through the running application once the backend interface is available.
