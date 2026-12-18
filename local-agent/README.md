# ORBIT Local Agent

The agent runs on the developer's host and makes outbound HTTPS requests to ORBIT. Kubeconfig contents, client certificates, Docker sockets, and repository source are not sent to the backend. The agent accepts a fixed set of task types; it never runs shell strings received from ORBIT.

## Requirements

- Python 3.10 or newer
- `kubectl` configured for a local Minikube or Kind cluster
- `minikube` for Minikube image loading, or `kind` for Kind image loading
- Access to the host Docker image store used by ORBIT's existing build workflow
- ORBIT reachable over HTTPS, or `http://localhost` for local development

The account used by `kubectl` needs permission for the selected namespace's Deployments, Services, Pods, ConfigMaps, Secrets, Ingresses, PVCs, HPAs, and NetworkPolicies. The agent uses the selected kubeconfig context on each command and does not change the default context.

## Linux

From the ORBIT checkout:

```sh
cd local-agent
python3 -m venv .venv
. .venv/bin/activate
python -m pip install --upgrade pip
pip install -e .
orbit-agent register --backend-url http://localhost:8000
```

Paste the short-lived pairing code at the hidden prompt. In ORBIT, approve the pending agent. Then start the polling service:

```sh
orbit-agent run
```

The credential is stored under `~/.config/orbit-agent/config.json` with mode `0600`; its directory uses mode `0700`. For a remote backend, use its HTTPS URL and a trusted TLS certificate.

## Windows PowerShell

```powershell
cd local-agent
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e .
orbit-agent register --backend-url http://localhost:8000
```

Paste the pairing code at the hidden prompt, approve the agent in ORBIT, then run:

```powershell
orbit-agent run
```

Install `kubectl`, Minikube or Kind, and Docker Desktop, and verify that the selected `kubectl` context can query nodes before pairing. Windows stores the credential in `%APPDATA%\ORBIT\agent\config.json`, protected with Windows DPAPI for the current user. Revoke the agent in ORBIT to invalidate the token; `orbit-agent logout` also removes the local copy.

## Pairing and lifecycle

1. In Kubernetes, choose **Connect Local Agent**. ORBIT displays a random, single-use pairing code that expires after five minutes.
2. Run the `register` command above. It sends the pairing code over TLS and stores the returned revocable token locally. The token is never shown in the browser.
3. Approve the pending agent in ORBIT. Until approval, the agent reports status but does not poll for tasks.
4. Select an available Minikube or Kind context. The agent uses `kubectl --context=<selected>` and leaves the user's default context unchanged.
5. Disconnect pauses task delivery. Revoke invalidates the credential server-side. `orbit-agent logout` removes the local token file.

Pair codes are never persisted in plaintext in PostgreSQL. Agent bearer tokens expire after 30 days, rotate automatically when seven days remain, and are stored as SHA-256 digests in PostgreSQL. A 10-minute overlap lets a just-rotated agent recover from a lost response. The host agent polls tasks every two seconds and sends cluster heartbeats approximately every fifteen seconds.

## Supported operations

- Detect cluster versions, nodes, and namespace counts.
- List namespaces, Pods, Deployments, and Services.
- Apply approved, namespaced manifests after local schema dry-run.
- Load built Docker images into Minikube or Kind and wait for Deployment rollout.
- Retrieve bounded Pod logs.
- Scale only Deployments labelled as ORBIT-managed after explicit confirmation.

The agent rejects cluster-scoped resources, unsupported Kubernetes kinds, manifests targeting a different namespace, and images outside the backend's successful build records. No Minikube/Kind deployment has been verified unless an actual local cluster is used for that verification.
