# Gateway board on your computer, HQ on the server (SCRUM-68)

For any team member with the Gateway board on USB. Your computer reads the board and publishes to the HQ server's broker over Tailscale. The HQ stack runs on the server only ([server.md](server.md)); you do not need Docker.

## 1. Tailscale

1. Accept the tailnet invitation (from Ron), install Tailscale from <https://tailscale.com/download>, and log in with the invited account.
2. Check: `tailscale ping solaris-hq` answers. `https://solaris-hq.<tailnet>.ts.net` opens HA in the browser.

## 2. Python

From the repository's `project/` folder (Python 3.12 or newer):

```powershell
# Windows
python -m venv .venv
.venv\Scripts\pip install -r gateway\requirements.txt
```
```sh
# Linux / macOS
python3 -m venv .venv && .venv/bin/pip install -r gateway/requirements.txt
```

On Linux, your user must be in the `dialout` group to open the board (`sudo usermod -aG dialout $USER`, then log in again).

## 3. Your credentials file (never in git)

Ron gives you the server's `publisher` password through the password manager. Keep it in a file in your home folder, not in the repository and not in shell history:

`~/.solaris/hq-mqtt.env` (Windows: `%USERPROFILE%\.solaris\hq-mqtt.env`)
```
SOLARIS_MQTT_HOST=solaris-hq
SOLARIS_MQTT_PORT=1883
SOLARIS_MQTT_USER=publisher
SOLARIS_MQTT_PASSWORD=CHANGE_ME
```

On Linux and macOS: `chmod 600 ~/.solaris/hq-mqtt.env`. `publish.py` reads these four variables from the environment. Load them into the terminal you run it from:

```powershell
# Windows PowerShell
Get-Content "$HOME\.solaris\hq-mqtt.env" | Where-Object { $_ -match '^[A-Z_]+=' } |
  ForEach-Object { $k, $v = $_ -split '=', 2; Set-Item "env:$k" $v }
```
```sh
# Linux / macOS
set -a; . ~/.solaris/hq-mqtt.env; set +a
```

## 4. Publish

Plug in the board, find its port (Windows: Device Manager → Ports, for example `COM5`; Linux: `/dev/ttyACM0`), then, from `project/`:

```powershell
.venv\Scripts\python gateway\publish.py --serial COM5 --log "$HOME\.solaris\usb-$(Get-Date -Format yyyy-MM-dd).jsonl"
```
```sh
.venv/bin/python gateway/publish.py --serial /dev/ttyACM0 --log ~/.solaris/usb-$(date +%F).jsonl
```

- `--log` keeps every raw line from the board: the evidence if something goes wrong.
- Stop with Ctrl+C. It prints a summary: published, waited for the broker, dropped.
- If the broker refuses the login, the script stops with "check SOLARIS_MQTT_USER / SOLARIS_MQTT_PASSWORD".
- Only one person publishes at a time; see [request 1](#requests-for-yair-gateway) below.

## 5. Check that data arrives

1. `publish.py` prints `line N: solaris/nodes/<id>/location` (and so on) for each message sent.
2. Open the Field Console at `https://solaris-hq.<tailnet>.ts.net`. The nodes appear, and the "last seen" time moves every report interval (30 s).
3. Ron can check the database on the server ([server.md, step 7](server.md#7-checks)).

## If the internet drops

`publish.py` keeps up to 10,000 messages in memory while the broker is unreachable. It reconnects every 1–10 s and then sends them in order. With 3 nodes reporting every 30 s (about 30 messages a minute, an estimate), that is about 5 hours.

The buffer is lost if `publish.py` stops, crashes, or the computer sleeps. Keep the computer awake and plugged in: on Windows, Power settings → never sleep while plugged in. The `--log` file still has every frame, and it can be replayed later with `publish.py --sink-log <file>`.

## Requests for Yair (gateway/)

`publish.py` already works with a remote broker: host, port, user and password come from the environment or flags. No change is needed to start. Four improvements:

1. **Unique MQTT client id.** The client id is always `solaris-gateway`. If two people run `publish.py` against the server at the same time, the broker disconnects one every time the other reconnects, and both keep flapping. Please use `solaris-gateway-<hostname>`, or a `--client-id` option. Until then: one publisher at a time.
2. **Send the outage buffer when the connection is back**, not only when the next frame arrives (`drain()` runs from `flush()` per frame). With 30 s reports this delays a backlog by up to one interval. With a quiet radio it can wait much longer.
3. **Optional: keep the outage buffer on disk**, so a crash, Ctrl+C or a sleeping laptop during an outage does not lose it. The `--log` replay is the workaround.
4. **Optional: `--credentials FILE`** (the `KEY=value` format above), so nobody has to load environment variables by hand.
