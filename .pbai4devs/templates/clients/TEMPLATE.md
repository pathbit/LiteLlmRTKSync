---
description: Declarative client policy of AgentDevKit.
---

# Clients

[ADAPTERS.json](ADAPTERS.json) defines the IDs, aliases, formats, dependencies,
entry points, and official sources of the clients. The shared helper validates
this data before it generates any file.

Edit this source when you update compatibility; the package and the sync use the
same policy. Do not add duplicate instructions to the destinations.
