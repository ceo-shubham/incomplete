# Local Skydive Deployment (Windows 11 + WSL2 + Docker)

This directory runs the full **Skydive** real-time network topology and protocols analyzer (`https://github.com/skydive-project/skydive`) on your Windows 11 laptop via WSL2 Ubuntu + Docker.

## Architecture

- **`skydive-analyzer`** (`skydive/skydive:latest`): Web UI, REST API, Gremlin query engine, embedded etcd (`:8082`, `:12379`)
- **`skydive-agent`** (`skydive/skydive:latest`, `host` net/pid, privileged): Live Linux topology (`netlink`, `netns`, `docker`, `socketinfo`, `lldp`), `afpacket`/`pcap`/`ebpf` flow capture, and packet injection (`:8081`)
- **`elasticsearch`** (`docker.elastic.co/elasticsearch/elasticsearch:7.17.24`): Persistent storage for topology history, flows, metrics, and raw packets (`:9200`)
- **`docker-api-shim`** (`python:3.12-alpine`): Bridges Skydive's legacy Docker API `v1.18` client to WSL2's Docker Engine (`API >= 1.40`)

## Quick Usage (Windows)

- **Start Skydive & open Web UI**: Double-click `start-skydive.bat` (or run `.\start-skydive.ps1`).
  - Pass `-NoBrowser` to start without opening a browser tab.
- **Web Dashboard**: Open `http://localhost:8082`
- **Check Status**: Run `.\status-skydive.bat`
- **Stop Stack**: Run `.\stop-skydive.bat` (preserves Elasticsearch and etcd data volumes)
- **CLI Client (Windows)**:
  - `.\skydive-cli.bat status`
  - `.\skydive-cli.bat query "G.V().Has('Type', 'container').Values('Name')"`
  - `.\skydive-cli.bat query "G.V().Flows().Limit(10)"`
  - `.\skydive-cli.bat capture list`
  - `.\skydive-cli.bat query "G.At('-5m').V().Count()"`
- **CLI Client (WSL2 Ubuntu)**:
  - `skydive client status`
  - `skydive client query "G.V().Values('Name')"`

## Source Repository

The upstream Skydive source repository is cloned at:
`C:\Users\VICTUS\.gemini\antigravity\scratch\skydive`
