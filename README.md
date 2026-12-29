# Dyson HushJet (local) for Home Assistant

A Home Assistant integration for the **Dyson HushJet Purifier Compact (HJ10, product type 897)**.
It talks to the purifier over its local MQTT protocol on your network: no Dyson cloud at runtime,
no polling of a cloud API, state changes pushed within a second.

It does one model and does it from measurements: every message it sends or reads was recorded
on a real HJ10 first. The protocol is written up in
[`docs/protocols/dyson-hj10.md`](https://github.com/jrmy-dev/smartthings-edge-drivers/blob/main/docs/protocols/dyson-hj10.md),
in the companion repository of SmartThings Edge drivers.

Not affiliated with or endorsed by Dyson. "Dyson" and "HushJet" are trademarks of Dyson.

## Why another Dyson integration

Home Assistant has no Dyson integration of its own, and the community integration
[libdyson-wg/ha-dyson](https://github.com/libdyson-wg/ha-dyson) does not know product type 897:
adding the HJ10 fails with `Unknown device type for ProductType: 897`. A pull request adds it
there ([#321](https://github.com/libdyson-wg/ha-dyson/pull/321)) but nothing has been merged
upstream since August 2025, and some forks carry the HJ10 instead.

This integration is not a fork. It has its own domain (`dyson_hushjet`), so it can sit next to
`ha-dyson` or one of its forks without conflict, and it only depends on `paho-mqtt`, which Home
Assistant already ships.

## Entities

| Entity | What it does |
|---|---|
| Fan | On/off, 10 speeds (10 % steps) and the `auto` preset. In auto the purifier does not report the speed it chose, so the percentage is empty. |
| PM2.5, PM10 (µg/m³) | Read every 60 s: the purifier never sends them on its own. |
| Electrostatic filter life, Carbon filter life (%) | From the product state. |
| Night mode (switch) | The purifier's night mode. |

The HJ10 has no oscillation, no heating, and no VOC, NO2, formaldehyde, temperature or humidity
sensor, so none of these entities exist. The sleep timer is not exposed.

## Before you start

You need three things:

1. **The purifier's IP address.** The purifier does not announce itself on the network, so there
   is no discovery. Give it a fixed DHCP lease in your router and use that address.
2. **Its serial number**, as `XXX-XX-XXXXXXXX`.
3. **Its local MQTT password.** This is not your MyDyson password: it is a per-device secret the
   Dyson cloud hands out once, encrypted, to the MyDyson app. Get it once with `dyson-probe`:

   ```sh
   git clone https://github.com/jrmy-dev/smartthings-edge-drivers
   cd smartthings-edge-drivers/tools/dyson-probe
   python -m venv .venv
   .venv/bin/pip install -r requirements.txt        # Windows: .venv\Scripts\pip
   .venv/bin/python probe.py credentials --email you@example.com --country FR
   ```

   You type your MyDyson password and the code Dyson emails you. The serial number and the
   local password are then in `out/credentials.json`. Keep that file private. The
   [dyson-probe README](https://github.com/jrmy-dev/smartthings-edge-drivers/tree/main/tools/dyson-probe)
   explains the rest.

   The local password changes when the purifier's Wi-Fi is set up again. Home Assistant then asks
   for the new one.

## Install

With [HACS](https://hacs.xyz): search for **Dyson HushJet (local)**, install it and restart
Home Assistant.

If the search finds nothing yet, your HACS has not refreshed its list: add the repository under
HACS → ⋮ → **Custom repositories** (`https://github.com/jrmy-dev/ha-dyson-hushjet`, type
**Integration**) instead.

By hand: copy `custom_components/dyson_hushjet` into your Home Assistant `config/custom_components/`
folder and restart.

Then **Settings → Devices & services → Add integration → Dyson HushJet (local)** and enter the
IP address, serial number and local password. The integration connects once and waits for the
purifier's state before creating the entry, so a wrong address, serial or password is reported
right away. **Reconfigure** on the entry changes the address or the password later.

## How it works

- Plain MQTT 3.1.1 on TCP 1883, user name = serial number, password = local password. The
  purifier refuses wildcard subscriptions, so the integration subscribes to the exact topics
  `897/<serial>/status/current` and `897/<serial>/status/faults`.
- State changes, from the buttons, the MyDyson app or Home Assistant, are pushed by the
  purifier. The integration asks for the sensor data every 60 s, and for the full state every
  5 minutes in case a push was missed.
- If the connection drops, or the purifier stops answering for 150 s even though the connection
  looks open, the integration reconnects with a backoff from 5 s to 5 minutes. Each connection
  uses a new client id of at most 23 characters: the HJ10 refuses longer ones.
- Commands: `fpwr` (power), `fnsp` (speed 1 to 10, sent with `auto=OFF`), `auto`, `nmod`
  (night mode). Nothing else is ever written.

## Tested

- Home Assistant 2026.10.4 and 2026.12.2.
- A real HJ10 added through the config flow in a test Home Assistant: state, PM2.5/PM10 and
  filter life read, pushes received, and commands sent from Home Assistant (on at 30 %, then
  off), each reflected in the state in under a second.
- Preset `auto` and night mode were not switched from Home Assistant on the real unit; their
  messages match the recordings of the purifier's own buttons and app.
- The test suite replays MQTT sessions recorded on that purifier, firmware
  `0897PF.00.01.004.0007` (button presses, the MyDyson app, a speed change).

Feedback from other HJ10 owners is welcome, and so are recordings from other firmware versions
(`dyson-probe listen` then `anonymize`).

## Development

Home Assistant does not run on Windows; run the tests on Linux, macOS, WSL or in Docker:

```sh
python -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

```sh
docker run --rm -v "$PWD":/src -w /src python:3.14 sh -c \
  "pip install -q -r requirements_test.txt && pytest -q"
```

`tests/fixtures/` holds anonymised recordings from the real purifier (serial masked, no IP, no
password), shared with the SmartThings driver.

Releases follow [semantic versioning](https://semver.org) and are cut from the
[conventional commits](https://www.conventionalcommits.org) by `scripts/release.sh`: it bumps
`manifest.json`, writes [CHANGELOG.md](CHANGELOG.md), tags `vX.Y.Z` and creates the GitHub
release that HACS offers as an update.

## License

[Apache-2.0](LICENSE).
