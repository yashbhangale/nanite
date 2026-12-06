# Nanite Developer Toolkit

The desktop image includes VSCodium, Neovim, Git, Python 3, uv, Node.js with npm, GCC, Clang, CMake, and rootless Podman. Run container commands as your desktop user. Use a persistent live session or an installed system to keep your containers and user-local environments across boots.

## Scientific Python and notebooks

The image has a read-only Python environment with JupyterLab, NumPy, Pandas, SciPy, scikit-learn, and Matplotlib. Use it to run a script or start the notebook server.

```sh
nanite-dev run data python analysis.py
nanite-dev jupyter --directory ~/Projects --port 8888
```

Open the tokenized localhost URL printed by JupyterLab. The application launcher also has a JupyterLab entry. Use VSCodium or Neovim to edit files normally.

For a separate development project, `uv venv --python /usr/bin/python3` creates an environment in the project directory. Use `uv pip install` within that environment.

## Optional profiles

Run `nanite-dev status` to see what is installed. Each optional profile is an isolated environment under `$XDG_DATA_HOME/nanite/dev` or `~/.local/share/nanite/dev`.

| Profile | Main packages |
| --- | --- |
| `pytorch` | CPU PyTorch, Transformers, Accelerate and Sentence Transformers |
| `tensorflow` | CPU TensorFlow |
| `llm` | LangChain and LlamaIndex |
| `vision` | Headless OpenCV with image processing for notebooks and scripts |
| `vector` | Qdrant client with embedded local vector collections |

```sh
nanite-dev install pytorch
nanite-dev run pytorch python -c 'import torch; print(torch.__version__)'
nanite-dev kernel pytorch
nanite-dev jupyter
```

Select **Nanite pytorch** in JupyterLab for that notebook. Profile installs use checksum-locked CPython 3.13 wheel dependencies on Linux AMD64. Fetch model weights separately in your project when needed.

## Optional command-line tools

```sh
nanite-dev tool install helm
nanite-dev tool run helm version
nanite-dev tool install tofu
nanite-dev tool run tofu version
sudo apt install kubernetes-client awscli postgresql-client sqlite3
```

Helm and OpenTofu are installed per user from pinned release archives. The Debian packages provide kubectl, AWS CLI, PostgreSQL's client, and SQLite. Choose a Kubernetes client version compatible with your cluster.
