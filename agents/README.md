# Nanite workspace agent

The bundled agent runs read-only workflows against a directory you choose. It uses a private Bubblewrap sandbox and a bundled MCP stdio server. A working Linux user namespace is required.

```sh
nanite-agent install --workspace /path/to/project
nanite-agent run inventory
nanite-agent run digest --path README.md
nanite-agent mcp
```

In the AI Bar, type `Run workflow inventory` or `Run workflow digest README.md`. `Run agent workspace` also runs the inventory. Paths are relative to the selected project.

Use `nanite-agent configure --workspace DIRECTORY` to change the project. `nanite-agent start inventory` runs it under the desktop user's systemd manager with resource limits. Use `nanite-agent status` to see its current state and resource counters, `nanite-agent stop` to stop that job, `nanite-agent logs` for the last result, and `nanite-agent audit` for recent execution records. Uninstall removes the workspace profile. The project and audit records remain available.

## Approved document summaries

Configure credentials through the [AI gateway](../ai-gateway/README.md), then choose a specific provider and model.

```sh
nanite-agent configure --model provider:model
nanite-agent run summary --path README.md --approve-share
nanite-agent configure --offline
```

The approval applies to the named file and its configured gateway route. The model returns a text summary. Inventory and digest stay offline, and the sandbox itself always has an isolated network namespace. Nanite keeps the last output in the user's private state directory and records workflow events and resource measurements separately.

The workspace agent catalogs only its bundled MCP tools. See the [upstream integration review](UPSTREAM.md) for Hermes Agent, OpenHands, Agent Zero, n8n, and Node-RED.
