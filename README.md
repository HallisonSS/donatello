# ia-agent: agent-api (painel HUD) + agent-worker (monitor e ações) sobre malha WireGuard

```
ia-agent/
├── compute/                  # servidor de COMPUTAÇÃO (este repo roda aqui)
│   ├── docker-compose.yml    # agent-api + agent-worker (Redis/Postgres/Ollama são remotos)
│   ├── docker-compose.docker.yml   # opcional: socket Docker p/ ações docker_*
│   ├── .env.example          # copie para .env
│   └── agent/
│       ├── Dockerfile  requirements.txt
│       ├── common/   config.py bus.py db.py llm.py actions_spec.py schema.sql
│       ├── app/      main.py  static/{index.html,hud.css,hud.js}      -> agent-api :8000
│       └── worker/   worker.py monitor.py rules.py executor.py       -> agent-worker
├── data/                     # servidor DATA (Postgres + Redis presos ao IP do wg0)
├── wireguard/                # exemplos de wg0 (hub, peers) e override do Ollama
├── scripts/check_wg.sh       # valida VPN, MTU, Redis, Postgres e Ollama antes de subir
└── README.md
```

## Fluxo
monitor (worker) → `alerts_stream` → worker aplica regras → `decisions_stream` + Postgres →
ação **baixo risco** vai a `actions_stream` e executa sozinha; **médio risco** vira *aprovação pendente* →
admin aprova no painel → `actions_stream` → executor confere a aprovação **no banco** e executa → auditoria em `actions`/`events`.

## Pontos que não podem errar
1. **Hub encaminha entre peers**: `PostUp = sysctl -w net.ipv4.ip_forward=1; iptables -I FORWARD 1 -i wg0 -o wg0 -j ACCEPT`; no hub cada peer tem `AllowedIPs = 10.8.0.X/32`; em cada peer o hub tem `AllowedIPs = 10.8.0.0/24`. Se `ping` Compute→Data falhar, é aqui. Torne `ip_forward` permanente em `/etc/sysctl.d/`. Azure: libere UDP 51820 no NSG.
2. **Postgres/Redis só no IP do wg0** (`WG_BIND_IP:porta`). Com o Docker, isso exige o wg0 já levantado: instale `data/docker.service.d-wg.conf` em `/etc/systemd/system/docker.service.d/wg.conf` e rode `systemctl daemon-reload`.
3. **MTU**: wg0 com 1420 e a rede Docker do compute já está em 1420. Sem isso, consultas grandes travam.
4. **Senhas só hex** (`openssl rand -hex 24`), `.env` sem aspas nem espaços. `POSTGRES_PASSWORD` só vale na primeira criação do volume; para trocar depois use `ALTER USER`.
5. **Redis `noeviction`** + `appendonly`: mensagens das streams nunca são descartadas por memória.
6. **Ollama no IP do wg0** (`wireguard/ollama-override.conf`) e `OLLAMA_URL` com esse IP. Firewall da máquina do Ollama: 11434 só para `10.8.0.0/24`.
7. **Schema**: o worker aplica `schema.sql` sozinho (idempotente). Se o Postgres do Data já existe, não precisa do `data/`: só confirme o bind no IP do wg0.
8. **Painel**: `API_BIND=127.0.0.1` por padrão. Para acessar de outra máquina, ponha atrás do Nginx/WireGuard, ou use `API_BIND=<IP do wg0 do compute>`. Nunca exponha na internet sem HTTPS. Tokens ≥ 24 caracteres.
9. **Allowlist**: toda ação passa por `common/actions_spec.py` (API e worker). Sem shell; parâmetros só inteiros em faixa ou valores de lista fixa. Ações médias exigem aprovação **registrada no Postgres**.
10. **Docker socket = root**. Só ligue `ENABLE_DOCKER=true` + `docker-compose.docker.yml` se precisar das ações `docker_*`.

## Subir
```bash
# 1) Data
cd data && cp .env.example .env && nano .env     # WG_BIND_IP = IP do wg0 do Data
docker compose up -d

# 2) Compute
cd ../compute && cp .env.example .env && nano .env
../scripts/check_wg.sh                            # tudo [ OK ]
docker compose up -d --build   # o build é feito só pelo agent-api; o worker reusa a imagem
docker compose logs -f agent-worker               # "schema do Postgres OK"
# painel: http://127.0.0.1:8000  (token = API_TOKEN_ADMIN ou API_TOKEN_VIEWER)
```
Com Docker liberado: `docker compose -f docker-compose.yml -f docker-compose.docker.yml up -d`.

## Diagnóstico rápido
| Sintoma | Causa provável |
|---|---|
| `agent-worker` loga "conexão com o server Data falhou" | wg0 caiu, hub sem FORWARD, senha Redis errada |
| painel: "Redis indisponível" (503) | idem; veja `curl localhost:8000/health/deps` |
| Postgres/Redis não sobem após reboot do Data | Docker subiu antes do wg0 (item 2) |
| Chat 502 | Ollama fora do ar e sem `OPENAI_API_KEY`; teste `curl $OLLAMA_URL/api/tags` |
| mensagens em `dead_stream` | payload inválido; veja o campo `error` (`XRANGE dead_stream - +`) |

## Instalar no host (se ainda não tiver)
`docker` + plugin `compose` (v2), `wireguard` (`wg-quick`), `iptables` no hub, `curl`. Nada mais: Python e dependências ficam dentro da imagem.
