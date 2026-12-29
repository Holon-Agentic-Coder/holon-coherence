# holon-coherence

> **High-coherence, low-entropy optimisation gateway for fractal coding agents.**

`holon-coherence` is part of the **Holon** family of self-improving, fractal intent coding agents, used to optimise LLM
usage, eliminate token waste, and drive informational entropy to zero across autonomous execution loops.

It operates as a wire-level HTTPS interception proxy and optimisation layer, eliminating quadratic context bloat
($O(N^2)$) and cognitive friction transparently via standard proxy routing, requiring **zero code modifications** to the
client agent.

---

## ⚡ Key Capabilities

1. **Context Cleaning & Tool Deduplication**: Intercepts outbound conversation histories, hashes returned tool payloads
   (`cat`, `ls`, file reads via SHA-256), and replaces identical historical outputs with structural tombstones while
   preserving active turns and modified files verbatim.
2. **Hybrid & Semantic Local Cache**: Disk-backed SQLite exact and Jaccard semantic caching that short-circuits repeated
   requests locally at **0 prompt/output tokens and sub-5ms latency**.
3. **Provider Prompt Cache Optimisation**: Anchors static context at the prefix and automatically injects
   provider-specific cache control breakpoints (`"cache_control": {"type": "ephemeral"}`) to unlock 80–90% cost
   discounts.
4. **AST & Keyword Codebase Indexing**: Symbol-based AST mapping to replace brute-force Turn 0 codebase dumping, cutting
   initial prompt sizes by $\ge 99\%$.
5. **OpenBrain Episodic Memory**: Persistent cross-session lesson registry that prevents repetitive trial-and-error
   loops across separate development trajectories.
6. **Ringer Multi-Agent Tiering**: Dynamic delegation between Tier 1 Flagship reasoning models (Architect) and Tier 2
   high-throughput execution models (Executor) with subtask result compression.
7. **Transparent Wire Telemetry**: Non-synthetic wire-level transaction logging (`transactions.jsonl`) capturing raw
   requests, cleaned requests, SSE streams, TTFT latency, and exact token counts.
8. **Live Telemetry & Local LLM Adapters**: In-memory cumulative metrics dashboard served at `/holon/`, CLI reporting
   (`holon-coherence metrics`), and transparent protocol translation (Gemini v1beta <-> OpenAI ChatCompletions and
   Anthropic local normalisation) for self-hosted LLM runners.

---

## 📋 Prerequisites & Automated Setup

`holon-coherence` automates prerequisite verification and environment provisioning entirely through the
[`Makefile`](Makefile), avoiding manual installations.

### 1. Automated Prerequisite Verification

Run the automated check to verify all dependencies (Docker CLI, Docker Buildx, Docker daemon, Conda, `uv` inside a Conda
environment, OpenSSL, and `npx` for Prettier). A missing Docker, Conda, `uv` or OpenSSL is a failure (exit 1); a missing
`npx`, or `uv` found on `PATH` only, is an advisory warning (exit 0):

```bash
make check-prerequisites
```

### 2. Automated Installation via Makefile

If any prerequisite is missing, install and configure it directly using the Makefile targets:

- **Docker (CLI, Buildx & Daemon)**:

  ```bash
  # Check Docker prerequisite and install/start if missing:
  make check-docker

  # Or install Docker directly for your OS (macOS Docker Desktop via Homebrew, or Linux Docker engine):
  make install-docker
  ```

  _(Because `holon-coherence` packages the complete interception proxy inside an isolated container, `mitmproxy` and
  `mitmdump` do NOT need to be installed on your host system)._

- **Conda Environment & `uv`**:

  ```bash
  # Installs Miniforge (if not installed) and provisions the target Conda environment
  # ('holon' unless you ask for another one):
  make create-conda-env

  # Provision a differently named environment instead:
  make create-conda-env CONDA_ENV=custom_dev

  # Activate the environment in your shell:
  conda activate holon
  ```

  The conda targets read the following variables (also listed by `make help`):

  | Variable               | Effect                                                                                                                                                                                                                                                                                                                                               |
  | ---------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
  | `CONDA_ENV`            | Environment to **read** / report in `make check-prerequisites`. Defaults to the active `$CONDA_DEFAULT_ENV`, or to `holon` when no environment is active.                                                                                                                                                                                            |
  | `CONDA_WRITE_ENV`      | **Derived, not a knob** - set `CONDA_ENV` instead. Environment `make create-conda-env` **writes** to. Defaults to `holon`, and follows `CONDA_ENV` when you pass it (`make create-conda-env CONDA_ENV=<name>`); it never follows an activated `base`.                                                                                                |
  | `CONDA_ALLOW_BASE`     | Deliberate consent to write into `base`. Only counts when typed on the make command line (`make create-conda-env CONDA_ALLOW_BASE=1`); an inherited `CONDA_ALLOW_BASE=1` is ignored, exactly like an inherited `CONDA_ENV=base`.                                                                                                                     |
  | `CONDA_PRUNE`          | `CONDA_PRUNE=1` (or `true`) **on the make command line** adds `--prune` to `conda env update` when the target environment already exists. Off by default, because pruning can remove packages you installed by hand; a `CONDA_PRUNE=1` exported in your shell is ignored, since it would strip an environment this target may never have created.    |
  | `CONDA_PROMPT_TIMEOUT` | Seconds the interactive prompt waits for an answer (default `20`). No answer is a refusal: the target prints what it would have run and exits non-zero. A shell whose `read` cannot time out (`dash`, the Debian/Ubuntu `/bin/sh`) is refused the same way rather than answered on your behalf — run `make create-conda-env CONDA_ENV=<name>` there. |
  | `NONINTERACTIVE`       | `NONINTERACTIVE=1` skips the interactive target-environment prompt and uses the requested `CONDA_ENV` (or the `holon` default). `CI=true` and a non-terminal stdin skip the prompt too.                                                                                                                                                              |

  An existing environment is updated with `conda env update -n <env> -f environment.yml`, a new one is created with
  `conda env create -n <env> -f environment.yml`. Writing to the shared `base` environment stays opt-in and must be
  asked for **in that same invocation**: either `make create-conda-env CONDA_ENV=base` / `CONDA_ALLOW_BASE=1` on the
  command line, or a typed `yes` at the prompt. A variable inherited from the shell (`export CONDA_ENV=base`) is not
  consent — the target refuses and says why. The three knobs differ on purpose: `CONDA_ENV` also honours an exported
  value, because naming the environment you work on is not consent to write to `base`, while `CONDA_ALLOW_BASE` and
  `CONDA_PRUNE` require command-line origin. One qualification to "inherited is never consent": make carries
  command-line assignments into sub-makes through `MAKEFLAGS`, so a value arriving that way still counts as command-line
  origin — `export MAKEFLAGS='CONDA_ENV=base'` is a deliberate act, not inherited state. The `base` route installs `uv`
  and `python=3.13` with `conda install -y -n base -c conda-forge` instead of the full `environment.yml`.

- **Build Docker Container**:

  ```bash
  make build-image
  # Or using the build-images alias:
  make build-images
  ```

- **Toolbelt Inspection & Code Quality**:

  ```bash
  # Inspect OS toolbelt dependencies (git, jq, shellcheck, uv, gh, npx, openssl):
  make tools

  # Run pre-commit secret leak prevention and scratch file detection:
  make pre-commit-check

  # Run comprehensive linters (Prettier, shellcheck, pre-commit-check):
  make lint

  # Run pre-commit checks and linters:
  make check
  ```

### 3. Local Directory Permissions

Read/write access to `~/.holon/` for certificate generation (`~/.holon/proxy-ca`), disk cache (`~/.holon/cache`), and
wire telemetry logs (`~/.holon/logs`).

---

## 🚀 Quick Start (Docker-First Architecture)

`holon-coherence` is designed as a lightweight CLI wrapper around Docker. This ensures **zero host system
dependencies**—the entire proxy engine (`mitmproxy`/`mitmdump`), TLS interceptor, and caching layers execute inside an
isolated container, eliminating host Python version conflicts, compilation issues, or proxy network pollution.

### 1. Install CLI Wrapper

Install `holon-coherence` into your system `$PATH` via `uv` (recommended):

```bash
# Standard installation directly from GitHub repository
uv tool install git+https://github.com/Holon-Agentic-Coder/holon-coherence.git
```

> **Shell Rehashing**: If your shell does not immediately find `holon-coherence` after installation:
>
> - For **zsh**: run `rehash` to immediately refresh command hashing.
> - For **bash**: run `hash -r` to reset remembered shell command locations.

#### For Local Contributors & Development:

For local contributors modifying `holon-coherence` (developed on Python 3.13), install from a local checkout using
`--editable`:

```bash
git clone https://github.com/Holon-Agentic-Coder/holon-coherence.git
cd holon-coherence
uv tool install --editable .
```

### 2. Manage the Proxy Container

The `holon-coherence` CLI automatically manages Docker images, volumes, certificates, and web credentials for you:

```bash
# Start proxy container (headless mitmdump proxy on 8080, no inspector)
holon-coherence start

# Run in background (detached)
holon-coherence start -d

# Opt in to the token-protected mitmweb inspector on 8081 (or set HOLON_COHERENCE_WEB=1 once in your shell)
holon-coherence start --web

# Start the inspector with an explicit token (defaults to HOLON_COHERENCE_WEB_PASSWORD or an auto-generated token;
# --web-password alone also enables the inspector, and is ignored with a warning under --no-web)
holon-coherence start --web --web-password "custom-secret-key"

# Publish the inspector on another host port (falls back to the next free port if occupied)
holon-coherence start --web --web-port 9090

# Display the active inspector token and its URL (--name selects a named container)
holon-coherence web-token
# (alias: holon-coherence web-key)

# Check container status (prints every exposed endpoint and a live optimisation summary)
holon-coherence status

# Display cumulative optimisation metrics (tool calls pruned, cache hit rate, TTFT, tokens reduced)
holon-coherence metrics

# Display optimisation metrics as raw JSON (reads from live proxy or falls back to transactions.jsonl)
holon-coherence metrics --json

# Stream container logs
holon-coherence logs -f

# Stop proxy container
holon-coherence stop
```

---

### 3. Automated Coding Agent Runners

`holon-coherence` provides first-class coding agent runners that automatically launch the optimisation proxy in the
background, configure proxy routing and certificate trust, map universal credentials, and execute the agent with full
wire telemetry and token optimisation enabled:

```bash
# Run Antigravity agent (interactive or CLI mode)
holon-coherence agy
holon-coherence agy -p "Refactor authentication flow"

# Run Claude Code agent
holon-coherence claude
holon-coherence claude --dangerously-skip-permissions

# Run OpenAI Codex / ChatGPT CLI agent
holon-coherence codex

# Run OpenCode agent
holon-coherence opencode

# Run Inflection Pi agent
holon-coherence pi

# Pass flags directly to underlying agent CLI using '--'
holon-coherence agy -- --help
holon-coherence claude -- --dangerously-skip-permissions

# Generic runner syntax
holon-coherence run-agent <agent> [agent_args...]
```

#### Direct Flag Passthrough (`--`)

To pass flags directly to child agent binaries without them being intercepted or parsed as runner options, use the
standard `--` delimiter:

```bash
# Pass help flag to agent binary rather than holon-coherence runner
holon-coherence agy -- --help

# Forward agent-specific flags directly to child agent CLI
holon-coherence claude -- --dangerously-skip-permissions
```

#### Universal Credentials (`HOLON_AGENT_KEY`) & Native Auth Fallback

- **Universal Credential**: Provide `HOLON_AGENT_KEY` in your host environment or inline:
  - `agy`: mapped internally to `GEMINI_API_KEY` and `AGY_USER_TOKEN` (not on the local model gateway route, see
    below).
  - `claude`: mapped internally to `ANTHROPIC_API_KEY`.
  - `codex`: mapped internally to `OPENAI_API_KEY`.
  - `opencode`: mapped internally to `OPENCODE_API_KEY`.
  - `pi`: mapped internally to `PI_API_KEY`.
- **Native Auth Fallback**: If `HOLON_AGENT_KEY` is omitted, the runner does not inspect or require vendor API keys;
  child subprocesses transparently inherit existing host authentication sessions (such as `~/.gemini`, `~/.claude.json`,
  or native OAuth tokens).

#### Claude Code Mode (`CLAUDE_CODE_EXPERIMENTAL_CODE_MODE`)

`holon-coherence claude` (and `holon-coherence run-agent claude`) sets `CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=1` by default
for the child process. Any caller-supplied value is preserved; to disable it for an invocation, pass `0` inline:

```bash
CLAUDE_CODE_EXPERIMENTAL_CODE_MODE=0 holon-coherence claude
```

#### Proxy Lifecycle & Teardown Policy

- **Background Daemon Mode (Default)**: The proxy container starts once in detached mode and stays running across
  invocations to eliminate container startup latency.
- **Ephemeral Teardown (`--ephemeral`)**: Pass `--ephemeral` to automatically stop and remove the proxy container when
  the agent process exits. Pre-existing proxy containers are preserved when `--ephemeral` is used to avoid disrupting
  concurrent sessions:
  ```bash
  holon-coherence agy --ephemeral -p "Run single task"
  ```
- **On-Demand Teardown (`holon-coherence stop`)**: Stops and removes the background container at any time:
  ```bash
  holon-coherence stop
  ```
- **Port Allocation & Conflict Detection**: Configure the proxy port via `--port <port>` or the `HOLON_PROXY_PORT`
  environment variable (default: `8080`). Port conflicts are detected during startup with actionable guidance.
- **Custom CA Certificate (`HOLON_CA_CERT`)**: Override the default CA certificate path used for TLS bundle merging by
  setting `HOLON_CA_CERT=/path/to/ca.pem`. Useful in CI/CD or containerised environments where the Holon CA certificate
  is mounted at a non-default location. Falls back to `~/.holon/proxy-ca/mitmproxy-ca-cert.pem` if unset or if the
  specified file does not exist.
- **Interactive TTY & Signal Forwarding**: Full interactive TTY attachment (`sys.stdin`, `sys.stdout`, `sys.stderr`)
  preserves ANSI styling, cursor controls, readline prompts, and terminal resize events (`SIGWINCH`), with clean exit
  code propagation.

#### Host-Local Model Servers (`--local-llm-base`)

#### Host-Local Model Servers & Protocol Adapters (`--local-llm-base`, `--local-llm-endpoint`, `--model`)

A model server on your own machine (Ollama, vLLM, LM Studio, vMLX, aphrodite, llama.cpp server) can be used as the
inference backend for supported coding agents.

When `--local-llm-base` (or `--local-llm-endpoint`) and `--model` are supplied:

- **Automatic Runner Environment Configuration**:
  - **Claude Code (`claude`)**: The runner sets `ANTHROPIC_BASE_URL` to route through the proxy, supplies a dummy
    `ANTHROPIC_AUTH_TOKEN="local"`, sets `USER="holon"`, and disables telemetry / prompt caching fallbacks.
  - **Antigravity (`agy`) through its model gateway**: the inspected `agy` binaries (bundled changelogs ending at 1.6.2
    and 1.6.3) contain no `AGY_GATEWAY_URL` setting, and no `agy` version or sign-in state is verified to honour it, so
    holon-coherence does not rely on it. With a local endpoint declared (`--local-llm-base`, `--local-llm-endpoint` or
    `HOLON_LOCAL_LLM_BASE`), `holon-coherence agy` and `holon-coherence run-agent agy` start `agy` only through its
    enterprise model gateway setting pointed at the proxy. For the `agy` process only, and overwriting whatever the
    calling environment holds, the runner sets
    `AGY_LLM_GATEWAY_URL=http://127.0.0.1:<proxy port>/holon-local/<host>:<port>` (the server name path, see "Each
    session reaches its own server" below),
    `AGY_LLM_GATEWAY_API_KEY` to a fixed placeholder that is never a real credential (not `HOLON_AGENT_KEY`),
    `AGY_LLM_GATEWAY_WIRE_PROTOCOL=openai`, `AGY_LLM_GATEWAY_MODELS=<model id>` and `AGY_DISABLE_AUTO_UPDATE=1`, and
    launches `agy --model <model id> --no-server <your arguments>`. `agy` then sends OpenAI chat completions to the
    proxy port, which forwards them unchanged to the local server and records them in the wire log.
    - **Closed proxy setting**: the `agy` process itself fails closed, while the shared proxy is unchanged.
      `HTTP_PROXY`, `HTTPS_PROXY` and `ALL_PROXY`, in upper and lower case, point at a loopback port on which nothing
      listens (a socket the runner holds bound, without listening, for the whole run); `NO_PROXY` and `no_proxy` hold
      only `localhost,127.0.0.1,::1`; and no `AGY_` variable is passed except the four gateway values and the auto
      update switch, so `AGY_LLM_GATEWAY_PROXY_URL` and any shared server switch are absent. This isolation rests on
      the proxy variables alone: the runner applies no operating system block and no firewall. A process that ignores
      the proxy environment, or that connects without using it, is therefore not blocked by the runner.
    - **Keys**: `HOLON_AGENT_KEY` is not passed as `GEMINI_API_KEY` or `AGY_USER_TOKEN` on the local route, and
      `GEMINI_API_KEY`, `GOOGLE_API_KEY`, `AGY_USER_TOKEN` and `HOLON_AGENT_KEY` are removed from the `agy` process.
      Without a local endpoint the key mapping is unchanged.
    - **Accepted launch forms**: only `holon-coherence agy --local-llm-base <base> --model <id>` as an interactive
      session or a prompt run (`-p`, `--print`, `--prompt`, `-i` or `--prompt-interactive` with its text) starts. The
      only other accepted arguments are `--model` naming the declared id and `--no-server`. Each is accepted with one or
      two dashes and with `=value`. Every other argument is refused, including every subcommand (`update`, `login`,
      `models`, `install`, `plugin` and any unknown word), any other option (such as `-m`, `--settings`, `--config` or
      `--server`) and any spelling of the model option that names another model.
    - **Refusals**: the run is refused with a message naming the reason, before any container starts, when no
      `--model` is given; an argument is outside the accepted list; the endpoint is not usable, has no port, uses the
      proxy port, or does not accept a TCP connection from the host; or the installed `agy` is older than 1.6.4 or its
      version cannot be read. Only the version check may start an `agy` process, and it runs only after every other
      check has passed. If the proxy container then cannot reach the endpoint, `agy` is not started and an
      `--ephemeral` proxy is stopped; a proxy this run started without `--ephemeral` keeps running.
    - **Version check**: the version is learned only by running the resolved binary as `agy --version`, without a
      shell, with stdin closed, a 5 second timeout and the same closed proxy setting, with no gateway, shared server or
      key variable. No package file or changelog is read. The trimmed output must be exactly one `X.Y.Z` version, with
      an optional leading `v`. A non-zero exit, a timeout, any other output or a version older than 1.6.4 refuses, and
      the message says which of these happened. To fix a refused check, install or update `agy` to 1.6.4 or newer
      outside the local route, then check that `agy --version` prints one version such as `1.6.4`.
    - **Oldest proven version**: 1.6.4. Older versions are not verified and are refused.
    - **Output cap**: `agy` caps output at 4096 tokens for a model family it does not recognise, such as a local
      model; long answers or file writes may be cut short.
    - **Sign-in states**: proven to honour `AGY_LLM_GATEWAY_URL` with `agy` 1.6.4 on a profile without a sign-in and
      on a profile with a Google file login. A sign-in held in the keychain is not verified.
    - **Not verified**: administrator gateway settings and `agy` settings files on the machine, which may take
      precedence over the environment; a shared `agy` server already running (`--no-server` is always passed); tool
      call round trips through the gateway; the spelling of the auto update switch, which was not confirmed against an
      `agy` build; and how the real `agy --version` behaves inside the closed proxy setting (that it needs no sign-in,
      sends no prompt and prints one version line was seen only outside it). None of these is detected, so a failure in
      one of them is not refused.
    - `holon-coherence run` still refuses a program named `agy` or `antigravity` (by name or full path, also after a
      leading `--`) when `HOLON_LOCAL_LLM_BASE` is declared, because it cannot pass the launch arguments.
      `holon-coherence agy --help` and `holon-coherence run-agent --help` state these rules.
    - Limit: a command that starts `agy` indirectly (for example `holon-coherence run sh -c agy`, or a wrapper script)
      is not detected.
    - A proxy started with a local endpoint does not declare one for a later run. `agy` run without a declared endpoint
      runs exactly as before and uses Google's cloud even on such a proxy, and the proxy forwards Google model requests
      from any session unchanged.
- **Anthropic Protocol Normaliser**: Local OpenAI/Anthropic-compatible engines often reject proprietary Claude API
  parameters. The proxy automatically normalises outbound requests targeting local endpoints by stripping unsupported
  fields (`thinking`, `output_config`, `context_management`, prompt caching `cache_control` annotations) and removing
  `anthropic-beta` headers.
- **Gemini v1beta <-> OpenAI ChatCompletions Bridge**: For Gemini v1beta REST requests addressed to the proxy itself
  (`http://127.0.0.1.nip.io:<port>`) and served by OpenAI-compatible local engines. No supported agent is verified to
  send them there today:
  - Translates `generateContent` and `streamGenerateContent` into OpenAI `/v1/chat/completions`.
  - Translates function calling declarations (`tools[].functionDeclarations`) to OpenAI `tools[].function`.
  - Translates assistant tool calls (`functionCall`) and user tool outputs (`functionResponse`) bidirectionally.
  - Translates OpenAI Server-Sent Events (SSE) streaming chunks and final finish reasons back to Gemini candidates
    format.
  - Zero modifications to cloud Gemini API calls (`generativelanguage.googleapis.com`).
  - Names the model set as `HOLON_LOCAL_MODEL` on the proxy container in the forwarded request instead of the model in
    the request path. This forwarding is currently unused: `agy` declares a local model id but sends OpenAI chat
    completions through its model gateway, not Gemini requests.
    When a later start declares a different id, the shared proxy container is recreated with a warning; other sessions
    sharing the proxy briefly lose interception and use the new id afterwards.

```bash
# Run Claude Code with local model server
holon-coherence claude --local-llm-base http://localhost:8000/v1 --model qwen2.5-coder-32b

# Run Antigravity through its model gateway with local model server (agy 1.6.4 or newer)
holon-coherence agy --local-llm-base localhost:8081 --model qwen2.5-coder-32b -p "Refactor authentication flow"

# Run Pi with local model server
holon-coherence pi --local-llm-base localhost:11434 --model ollama/llama3
```

A model server on your own machine is unreachable through a containerized proxy in two separate ways: the runner's
default `NO_PROXY` contains `localhost`, so the agent never asks the proxy at all, and even when it does, `localhost`
resolves to the container and the host's LAN address is unroutable from the Docker Desktop VM. Declaring the endpoint
handles both:

- **One endpoint, every spelling**: `localhost:11434`, `127.0.0.1:11434`, `[::1]:11434`, the host's own LAN address
  and this machine's host name (as `hostname` prints it, compared without regard to case) are treated as the same machine and are all routed to `host.docker.internal:<port>` inside the container, preserving
  the port. `--local-llm-base` accepts `host:port` or a whole base URL.
- **Interception, not bypass**: the matching `NO_PROXY` entries are removed from the agent's environment so requests
  reach the proxy and receive payload cleaning, response caching and wire telemetry. Requests keep their original
  authority in the wire logs (only the dial target changes), so `endpoint` still reads
  `http://localhost:11434/v1/chat/completions`. Once `NO_PROXY` is pruned, loopback ports (and literal local spellings:
  numeric/shortened loopback or unspecified addresses, IPv4-mapped IPv6, `0.0.0.0`, `::`, `localhost`, this machine's
  own reported host name, `host.docker.internal`, and `gateway.docker.internal`) that no session declared are refused by
  the proxy. Declare a local server port with `--local-llm-base <host>:<port>`,
  `holon-coherence start --local-llm-base <host>:<port>`, or `HOLON_LOCAL_LLM_BASE=<host>:<port>` (or keep it in
  `NO_PROXY` to bypass the proxy). Not recognised as this machine (and forwarded untouched): a custom name that resolves
  to it, other addresses of its own interfaces, and from inside a container its name and network address.
- **Never hijacks a real peer**: only loopback plus the declared address (and the host's own detected addresses) are
  rewritten. Other RFC1918 hosts, public endpoints and link-local addresses are left untouched, so a genuinely remote
  inference box on the LAN cannot be silently redirected onto the host. The port the proxy itself is published on is
  also never rewritten -- do not run the model server on the proxy port.
- **Remote servers are dialled where they are**: only a server on this machine (a loopback spelling or one of the
  host's own addresses) is reached through `host.docker.internal`. A declared server elsewhere,
  such as `10.0.0.7:8080`, is dialled at that address. When the container cannot reach it, the request fails with
  mitmproxy's 502 page carrying the connect error for that address, and the proxy log says
  `local server <host>:<port> could not be reached ... the request was not sent to any other server`. A host address
  declared alone is recorded with its `host.docker.internal` spelling, so it still counts as this machine. `start` turns a
  `HOLON_HOST_LOCAL_HOSTS` list in the older comma form, without `;`, into declared servers using this machine's
  addresses, so a host address in it still counts as this machine. Inside the container a comma list reaches only its
  loopback and `host.docker.internal` spellings through the gateway; any other server in it, such as `10.0.0.7:11434`,
  is dialled where it is.
- **Verified before it changes anything**: pruning happens only after the proxy container proves it can dial the
  endpoint through the host gateway. If it cannot, `NO_PROXY` is left alone and the CLI prints why -- a working direct
  call is preferred over a broken proxied one. A server bound only to `127.0.0.1` (Ollama's default on Linux) needs
  `OLLAMA_HOST=0.0.0.0` (or `systemctl edit ollama.service`) to become interceptable that way.
- **Shared proxy**: the allow list is part of the container's environment. When a running container does not cover a
  newly required endpoint, it is recreated with the union of existing and new targets. A recreated proxy keeps every
  server already declared, and after a change of the host's own address it still counts one server as one (for the
  `;` form; see "Older comma form" below).
- **Each session reaches its own server**: a session started by `holon-coherence <agent>` names its local server by
  putting `/holon-local/<host>:<port>` into every base address it hands the agent (`ANTHROPIC_BASE_URL`,
  `OPENAI_BASE_URL`, `AGY_GATEWAY_URL` and `AGY_LLM_GATEWAY_URL`), overwriting a value of the same variable from your
  shell. Two sessions with different local servers can therefore share one proxy, and each reaches its own server
  whatever the order the servers were declared in. A request without a name reaches a server only when exactly one is
  declared; with several, it is refused with status 421. A garbled name, such as one whose port is not plain digits,
  is refused with status 400. `holon-coherence run` and `holon-coherence ab-test` name the server of
  `HOLON_LOCAL_LLM_BASE` the same way for the agents they know (claude, codex, opencode, pi). When they write that
  named base address, they replace the caller's credentials so cloud keys never reach the local server: `ANTHROPIC_API_KEY`
  and `ANTHROPIC_AUTH_TOKEN` for claude (to `HOLON_AGENT_KEY` or `sk-ant-local`), and `OPENAI_API_KEY` for codex,
  opencode, and pi (to `HOLON_AGENT_KEY` or `sk-local`, across `holon-coherence <agent>`, `run`, and `ab-test`).
  Without a declared local endpoint, your `ANTHROPIC_API_KEY`, `ANTHROPIC_AUTH_TOKEN`, and `OPENAI_API_KEY` stay as
  they are for cloud traffic. An `ab-test` shell command shares one environment, so another client in the same command
  also gets the local route's key. When `holon-coherence run` is given `--proxy-url` on another host or port, every
  named base address and capability probe uses that host and port.
  - **Answers stay with their server**: the response cache, both its exact and its similarity lookup, keys every
    entry on the server a request is for (the named server, or the single declared server for an unnamed request), so
    two sessions with different servers never share a stored answer. Requests without a local server keep their
    entries as before. Streaming replies are never stored.
  - **Old proxies are refused**: before the first request of a session with a local endpoint, the command line asks
    the proxy for `/holon/api/capability`. A proxy that does not list local server names is refused with a message
    naming the fix: stop it with `holon-coherence stop`, then run `holon-coherence start --build` (or
    `holon-coherence start --port <port> --build` when using a non-default port; a `start --build` while the old proxy
    still holds the port would map the new one to another port). When the old proxy was already running and untouched,
    the message says nothing was started and nothing was sent; when this command started or recreated the container
    from a stale image, it states what it did and that nothing was sent.
  - **Older comma form**: in a list without `;`, this machine is one server per port (its loopback spellings,
    `host.docker.internal` and its current addresses), and every other address is a server of its own, whatever the
    order. So `localhost:11434,10.0.0.7:11434` declares two servers, and an unnamed request is refused with 421. A
    former host address in a flat list an older proxy wrote is also its own server, dialled where it is; the `;` form
    every current proxy writes keeps it with this machine.
  - **Limits**: an endpoint without a port, a non-loopback IPv6 address such as `[fd00::5]:8080`, or an endpoint
    carrying userinfo cannot be named. `holon-coherence run` and `holon-coherence ab-test` stop with an error before
    anything is started or sent when `HOLON_LOCAL_LLM_BASE` has any of those forms (so no `claude` prompt goes to the
    cloud silently, and userinfo is never echoed). For `holon-coherence <agent>`, a portless request without a name is
    refused with status 421 (`local server <host> was declared without a port, and its requests would reach this proxy
again; declare it with a port, for example --local-llm-base <host>:11434`), and a non-loopback IPv6 session keeps
    the unprefixed address and works only while its server is the only one declared. A loopback IPv6 endpoint
    (`[::1]:11434`) is named `127.0.0.1:11434` by both `holon-coherence <agent>` and `holon-coherence run`, because a
    client may percent-encode brackets in a path.
  - **Removing a server**: a declared server stays declared until the proxy is stopped. To remove one, run
    `holon-coherence stop` and start the sessions you still need again; each run declares only its own server.
- **Standalone proxy**: `holon-coherence start` accepts `--local-llm-base` directly on the CLI, reads the fallback
  endpoint from `HOLON_LOCAL_LLM_BASE`, or reads the allow list from `HOLON_HOST_LOCAL_HOSTS`:
  ```bash
  holon-coherence start --local-llm-base localhost:11434
  # or via fallback environment variable:
  HOLON_LOCAL_LLM_BASE=localhost:11434 holon-coherence start
  # or via raw container allow list:
  HOLON_HOST_LOCAL_HOSTS="localhost:11434,127.0.0.1:11434" holon-coherence start
  ```
  When a proxy is already running on the requested port, `start` with a local endpoint (`--local-llm-base` or
  `HOLON_HOST_LOCAL_HOSTS`) keeps the servers it declares beside the new one and prints
  `Keeping the local server(s) declared by the running proxy: ...`. On every path where `start` removes or replaces a
  running proxy without keeping its servers (no endpoint given, requested port free while a proxy runs on another port,
  or an explicit other `--port`), it prints `Dropping the local server(s) declared by the running proxy: ...` naming
  every server it drops (or reports when the running proxy's declared servers could not be read).
  Nothing prunes `NO_PROXY` for you in this mode, because no runner is launching the agent: your shell's `NO_PROXY` must
  not match the local endpoint (drop `localhost` / `127.0.0.1` from it) or the host client bypasses the proxy entirely.
  Note also that `start --web` publishes the mitmweb inspector on port 8081. When `--local-llm-base` names a port, the
  inspector never takes it and falls back to the next free port instead, so a model server on 8081 keeps its port. Pass
  `--web-port` to choose another inspector port.

---

### 4. Real-Time Web & CLI Metrics Dashboard

`holon-coherence` includes an in-memory cumulative optimisation metrics engine and real-time dashboard served directly
by the proxy without requiring external databases or third-party monitoring stacks.

#### Interactive Web Dashboard

Open `http://127.0.0.1:8080/holon/` in your browser (substituting your configured proxy port) to view the live dark-mode
dashboard:

- **Optimisation Cards**: Real-time counters for tool calls pruned/saved, tokens reduced, cache hit rate, average TTFT
  latency, prefill throughput, and decode throughput.
- **Token Usage Breakdown**: Input tokens, model output tokens, cache read tokens, and characters saved.
- **Live Updating**: Polls the proxy's lightweight JSON endpoint (`/holon/api/metrics`) every 3 seconds.

#### Terminal Metrics CLI

Inspect cumulative optimisation performance directly in the terminal:

```bash
# Formatted terminal summary
holon-coherence metrics

# Raw JSON telemetry output (ideal for automation, scripts, and scorecards)
holon-coherence metrics --json
```

If the proxy is offline, `holon-coherence metrics` automatically falls back to calculating cumulative statistics from
the persisted wire transaction ledger (`transactions.jsonl`).

#### Inspecting Live Traffic with mitmweb

`holon-coherence start --web` also runs the plain mitmweb request/response inspector next to the proxy. Use it to look
at individual flows as they happen, before any aggregation:

- **Requests**: method, full URL, request headers and the request body as Coherence forwards it, after payload cleaning.
- **Responses**: status code, response headers and the response body. Streamed (SSE) responses are relayed to the agent
  as they arrive, so for those mitmweb shows the status and headers but not the streamed body.
- **Cache status**: responses carry `X-Holon-*` telemetry headers. A response served from the Coherence cache has a
  `200` status with `X-Holon-TTFT-Ms: 0.00` and `X-Holon-Total-Time-Ms: 0.00`, while an upstream response carries the
  measured `X-Holon-TTFT-Ms`, `X-Holon-Streaming` and throughput headers. `X-Holon-Cache-Hit-Rate` shows the running hit
  rate. Provider-side prompt caching shows up in the response body's `usage` block.
- **TLS details**: the flow's Connection tab shows the client and server connections, including TLS version, cipher, SNI
  and the upstream server certificate.

**Enabling it.** The inspector is opt-in: pass `--web` to `start`, or set `HOLON_COHERENCE_WEB=1` (also `true`, `yes`,
`on`) in your shell so every host `start` enables it. `--no-web` overrides the variable for one start. Passing
`--web-password` on its own also enables the inspector; combined with `--no-web` the password is ignored and `start`
warns. A plain `start` runs a headless, mitmdump-only proxy with no inspector port and no token. The background proxies
started by `holon-coherence run`, `run-agent` and the agent shortcuts (for example `holon-coherence claude`) are always
headless.

> [!IMPORTANT] **Memory trade-off.** mitmweb keeps every captured flow, including request and response bodies, in memory
> for the life of the process, and mitmproxy 12 has no option to cap that (`view_filter` only hides flows; it does not
> drop them). A long-running `start -d --web` proxy carrying large LLM payloads therefore grows without bound. Turn the
> inspector on for a debugging session, clear flows from its UI as you go, and restart without `--web` (or with
> `--no-web`) for long-lived proxies.

**Opening it.** `start` prints the URL, in the form `http://127.0.0.1:<web_port>/?token=<token>`, in its endpoint block.
Open that URL in a browser. `holon-coherence web-token` (or `status`) prints it again later; pass `--name` to either for
a container started with `start --name`.

**How the token is resolved.** The first of these wins: `--web-password`, then the `HOLON_COHERENCE_WEB_PASSWORD`
environment variable, then a freshly generated random token (`secrets.token_urlsafe(16)`). It is saved to
`~/.holon/web-token` with mode `0600` and passed to mitmweb as `web_password`, so the UI never runs unauthenticated. The
full URL with the token is printed only to your terminal by `start`, `status`, the `metrics` table and `web-token`. It
is never printed in `metrics --json` output, in the container's own output (`docker logs` shows the token as hidden), or
in the wire logs, where `token=` query values are redacted by the existing secret scrubbing.

> [!WARNING] The inspector shows **raw, unscrubbed traffic**, including `Authorization` headers and API keys, because it
> renders the live flows themselves. Wire-log scrubbing applies to what is persisted and is unaffected. The inspector is
> published on `127.0.0.1` only and is token-gated. Do not re-publish it on another interface. Leave it off when you do
> not need it, for example on shared machines.

**Recovering the token of a manual `docker run`.** A container started by hand with `start --web` but without
`HOLON_COHERENCE_WEB_PASSWORD` in its environment generates its own token, which the host commands cannot read from the
container environment. `status` and `web-token` then report the inspector as running with the token unavailable and
print the recovery command, which reads the token the container saved:
`docker exec <container> sh -c 'cat "$HOME/.holon/web-token"'`.

**How endpoints and ports are reported.** The inspector defaults to host port `8081` (`--web-port` overrides it). If
that port is busy, or it is the proxy port or the `--local-llm-base` port, `start` falls back to the next free port and
says so. `start`, `status` and `metrics` print the ports actually in use, in the same table layout:

```text
----------------------------------------------------------------
  Exposed Endpoints
  Proxy Listen Address         : 127.0.0.1:8080
  Coherence Live Dashboard     : http://127.0.0.1:8080/holon/
  mitmweb Req/Resp Inspector   : http://127.0.0.1:8081/?token=<token>
----------------------------------------------------------------
```

`status` and `metrics` read the ports from the running container's Docker port mappings. When the container is down, or
was started headless (without `--web`), the inspector row reads `not running` rather than repeating an old URL from
`~/.holon/web-token`. For a running inspector, `status`, `metrics` and `web-token` read the token from that container's
own `HOLON_COHERENCE_WEB_PASSWORD` environment rather than from `~/.holon/web-token`, which holds only the token of the
most recent `start` whatever its `--name`; with several named containers each URL carries the token that container
accepts.

---

### 5. A/B Testing & Token Reduction Verification Suite

`holon-coherence ab-test` runs differential benchmarking over recorded authentic transaction traces to empirically
validate token reduction, character savings, tool output deduplication, and TTFT deltas between raw baseline and
optimized requests.

```bash
# Run A/B differential benchmark over recorded trace transactions
holon-coherence ab-test -f ~/.holon/wire_logs/transactions.jsonl

# Enforce minimum token reduction gate in CI (fails if reduction < 15%)
holon-coherence ab-test -f transactions.jsonl --fail-under-reduction 15.0

# Export structured JSON scorecard for analytics pipelines
holon-coherence ab-test -f transactions.jsonl --json > scorecard.json
```

See the [A/B Testing Guide](docs/ab_testing_guide.md) for full benchmark configuration, scorecard metric definitions,
and CI integration patterns.

---

### 6. Alternative: Direct Docker Invocation

If you prefer to invoke Docker directly without using the Python CLI wrapper:

```bash
# Build local container
docker build -t holon-coherence:latest .

# Run container (headless: the image's default command runs mitmdump only)
docker run --name holon-coherence --rm -it \
  -p 127.0.0.1:8080:8080 \
  -v ~/.holon/proxy-ca:/home/mitmproxy/.mitmproxy \
  -v ~/.holon/cache:/home/mitmproxy/.holon/cache \
  -v ~/.holon/logs:/tmp/wire_logs \
  holon-coherence:latest

# Run container with the mitmweb inspector at http://127.0.0.1:8081/?token=<token>
docker run --name holon-coherence --rm -it \
  -p 127.0.0.1:8080:8080 \
  -p 127.0.0.1:8081:8081 \
  -e HOLON_COHERENCE_WEB_PASSWORD="<token>" \
  -v ~/.holon/proxy-ca:/home/mitmproxy/.mitmproxy \
  -v ~/.holon/cache:/home/mitmproxy/.holon/cache \
  -v ~/.holon/logs:/tmp/wire_logs \
  holon-coherence:latest start --port 8080 --web --web-port 8081
```

### 7. Connect Any Agent (Inline Execution)

> [!IMPORTANT] **Why Inline Proxy Execution instead of `export`?**
>
> 1. **Prevents Terminal Session Contamination**: Running `export HTTP_PROXY=...` persists environment variables across
>    your entire interactive shell session. Subsequent unrelated CLI operations (such as `git clone`, `uv sync`,
>    `npm install`, `docker pull`, or `curl`) will attempt to route through the local proxy, failing or causing
>    connection errors if the proxy is stopped or if upstream registries reject MITM certificates.
> 2. **Deterministic Process Isolation**: Passing properties inline (or via `holon-coherence run`) binds proxy routing
>    and custom CA certificate bundles exclusively to the target agent process and its immediate subprocesses. Once the
>    agent exits, your terminal session remains in a clean, pristine state.
> 3. **Eliminates Cross-Tool Side Effects**: Different CLI runtimes handle proxy authentication, TLS trust, and timeouts
>    differently. Scoping proxy configuration strictly per command invocation eliminates elusive session-level debugging
>    issues.

#### Method A: Using `holon-coherence run` (Recommended)

```bash
# Wraps your agent process with isolated proxy settings and CA trust
holon-coherence run -- <your-agent-command>
```

#### Method B: Inline Shell Environment Variables

```bash
HTTP_PROXY="http://127.0.0.1:8080" \
HTTPS_PROXY="http://127.0.0.1:8080" \
NO_PROXY="localhost,127.0.0.1,api.github.com,github.com" \
SSL_CERT_FILE="${HOME}/.holon/proxy-ca/mitmproxy-ca-cert.pem" \
REQUESTS_CA_BUNDLE="${HOME}/.holon/proxy-ca/mitmproxy-ca-cert.pem" \
NODE_EXTRA_CA_CERTS="${HOME}/.holon/proxy-ca/mitmproxy-ca-cert.pem" \
<your-agent-command>
```

All outbound LLM traffic (Anthropic, Google Gemini, OpenAI) is automatically optimised, cached, and recorded without
altering your terminal's persistent state.

---

## 🛠 Development & Worktree Workflow

holon-coherence is developed and tested on Python 3.13. The repository's `.python-version` pins `3.13`, so running
`uv sync --group dev` from the worktree root creates a Python 3.13 virtualenv at `.venv`, downloading a 3.13 interpreter
through uv if the host does not have one. `pyproject.toml` declares `requires-python = ">=3.13"`, so the container image
installs the package on the mitmproxy base image's own interpreter.

When developing or executing tasks on `holon-coherence` within the Holon agentic workspace, use Git worktrees branched
off `origin/main` to maintain clean process and branch isolation:

```bash
# From the repository root (or any active worktree root), sync with origin:
git fetch origin main

# Create a dedicated worktree for your feature branch
git worktree add --no-track -b feat/<feature-name> ../feat-<feature-name> origin/main

# Navigate to worktree
cd ../feat-<feature-name>

# Create the Python 3.13 development virtualenv
uv sync --group dev

# Run test suite
uv run task test
```

### Developer Tasks (`taskipy`)

Lifecycle and code quality tasks are managed via `taskipy`:

| Task Command               | Description                                                                                         |
| :------------------------- | :-------------------------------------------------------------------------------------------------- |
| `uv run task test`         | Run unit test suite (excludes integration tests)                                                    |
| `uv run task test-docker`  | Run Docker integration test suite                                                                   |
| `uv run task lint`         | Run Ruff and module budget checks (type checking runs separately via `typecheck-ty`)                |
| `uv run task typecheck-ty` | Type-check src, tests and scripts with ty (error-on-warning, its own CI step and `make lint` stage) |
| `uv run task fix-ruff`     | Automatically fix Ruff lint and format errors                                                       |
| `uv run task clean`        | Clean build, cache, and bytecode artifacts (preserves `.venv`)                                      |

For agent behavioral rules, coding standards, and operational guidelines, see [AGENTS.md](AGENTS.md).

---

## 📚 Documentation

- [System Architecture](docs/token_reduction_architecture.md)
- [Measurement Plan & Empirical Telemetry](docs/token_reduction_measurement_plan.md)
- [A/B Testing & Token Reduction Verification Guide](docs/ab_testing_guide.md)
- [A/B Testing & Efficacy Verification (Background)](docs/token_reduction_ab_testing.md)
- **Methodical How-To Guides**:
  - [Context Cleaning & Deduplication](docs/methods/context_cleaning.md)
  - [Hybrid & Semantic Local Cache](docs/methods/local_cache_layer.md)
  - [Provider Prompt Cache Optimization](docs/methods/prompt_cache_optimization.md)
  - [AST & BM25 Codebase Indexer](docs/methods/rag_codebase_indexer.md)
  - [OpenBrain Episodic Memory Layer](docs/methods/openbrain_memory.md)
  - [Ringer Multi-Agent Tiering](docs/methods/ringer_framework.md)

---

## 📄 License

Licensed under the [Apache License, Version 2.0](LICENSE).
