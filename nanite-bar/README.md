# Nanite AI Bar

Press **Super+Space**. Use the arrow keys to select a suggestion, **Tab** to complete it, **Enter** to run it, and **Escape** to hide the bar.

Try `Show my RAM usage`, `Open YouTube`, `Find files invoice`, `Create a Python project example`, `Connect to Wi-Fi`, `Change brightness to 80%`, or `Switch to Everything Mode`. File search and direct file opening operate within your home directory. Wi-Fi activation by name uses a saved NetworkManager connection.

For local chat, [install the Ollama runtime and request a model download](../ai-runtime/README.md). For cloud chat, [configure a provider](../ai-gateway/README.md). Select a model in the bar and use `Ask AI:` to start a conversation. `Generate a terminal command to …` displays a suggestion for you to review.

Command history and model preference are stored locally in `${XDG_STATE_HOME:-$HOME/.local/state}/nanite-bar/state.sqlite3`. Chat uses the selected model and its configured provider. The bar processes recognized desktop commands locally. Try `Show AI hardware` for compute capabilities and model recommendations, or `Start Ollama` after installing the runtime.

### Registered agents

To launch tools you already installed, create `~/.config/nanite-bar/agents.json` as a map from names to argument lists. For example, this registers a local system information tool:

```json
{
  "system-info": ["/usr/local/bin/nanite-info"]
}
```

Run it with `Run agent system-info`. Registered commands run with the current user's permissions. Only register programs you trust. Starting a new agent runtime and installing agent connectors are later roadmap phases.
