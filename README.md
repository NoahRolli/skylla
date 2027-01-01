# Skylla

Control panel for my SO-101 robot arm. The arm follows my hand or face, searches
for objects, listens to voice commands and can be moved joint by joint in the
browser. Everything runs at home, without a cloud.

![Skylla with the view from above and the joint sliders](docs/images/control.png)

*Sample pictures: the interface is real, the camera images show a drawn 3D desk.*

> **Safety first:** The emergency stop in the interface (or the space bar) cuts the
> torque of all motors at once. The arm then drops. The real emergency stop is the
> 12 V plug.

## Hardware

| Part | Details |
|---|---|
| Arm | SO-101 follower (LeRobot / Hugging Face), 3D-printed, orange |
| Servos | 6 × Feetech STS3215, 12 V, bus servos with IDs 1 to 6 |
| Controller board | Waveshare Bus Servo Adapter (USB-C, CH343), jumper on **B** |
| Computer | Raspberry Pi 5, 4 GB, next to the arm |
| Wrist camera | USB camera, used for following and searching |
| Top camera | Raspberry Pi Camera Module 3 Wide, looks down on the workspace |
| Gripper (being printed) | ParaFlex with soft TPU fingers, plus a distance sensor (VL53L1X) above the wrist camera |

Joints: `shoulder_pan`, `shoulder_lift`, `elbow_flex`, `wrist_flex`, `wrist_roll`
in degrees, `gripper` from 0 to 100 %. The arm lifts about 150 g.

## How it works

```mermaid
flowchart LR
    browser[Browser or wall panel] -- HTTPS --> skylla
    metis[Metis<br/>voice assistant] -- text command --> skylla
    skylla["<b>Skylla</b><br/>on the Raspberry Pi"] -- USB --> arm[SO-101]
    cams[Wrist and top camera] --> skylla
    skylla <-- images, results --> argos[Argos<br/>image recognition]
    skylla -- audio --> whisper[Whisper<br/>speech to text]
    skylla -- joint angles --> daedalus[Daedalus<br/>3D model of the flat]
```

Skylla is the only program that talks to the arm. It finds the arm by itself as
soon as it is plugged in and powered. It contains no image recognition: that is
[Argos](https://github.com/NoahRolli/argos), a separate service. Without Argos,
hand control still works.

## Modes

| Mode | What the arm does |
|---|---|
| **Hold** | Stands up and holds its position. Each joint can be set with a slider |
| **Follow** | Index finger out: follows the hand. Any other hand pose controls the gripper, an open hand opens it. Without a hand it follows my face or a chosen object |
| **Search** | Looks around for an object by itself and points at it. I answer "yes" or "no", and it learns from that |
| **Park** | Folds down gently and switches the torque off |

![Skylla has found a mug and asks if it is the right one](docs/images/search.png)

New objects are taught with a few photos in the library:

![Library with examples and counterexamples](docs/images/library.png)

## Voice commands

In English, through the microphone button or through my voice assistant
[Metis](https://github.com/NoahRolli/metis):

`follow my hand` · `find the scissors` · `stop` · `park` · `open the gripper` ·
`higher` · `lower` · `yes` / `no` · `emergency stop`

## Safety

- **Dead man's switch:** when the last browser closes, the arm stops following.
- **Joint limits:** every movement is limited before it reaches the motors. The
  limits can be taught by hand, for example so that the arm never hits the table.
- **Gentle stop:** when the service stops, the arm parks first.
- **Cameras sleep:** both run only while the page is open or the arm follows or searches.
- **Login:** bcrypt, lockout after failed attempts, `HttpOnly` cookie. The emergency
  stop works without a login because it only leads to the safe state.
- **Network:** reachable at home or by VPN only, through a reverse proxy.
  Other devices get an error.

## Project structure

```text
backend/skylla/   FastAPI service
  arm.py            connection, states, modes, limits, emergency stop
  modes.py          movement: stand up, follow, search, park
  vision.py         wrist camera and hand tracking (MediaPipe)
  overhead.py       top camera
  argos_bridge.py   connection to Argos
  voice.py          speech to text and commands
  daedalus.py       sends the joint angles to the 3D model (display only)
  main.py           REST, WebSocket, camera streams, serves the frontend
frontend/         React, TypeScript, Vite, Tailwind CSS
service/          background service for Linux and macOS
scripts/          setup, joint test, early experiments
docs/             setup on the Pi, access through the proxy (German)
```

## Setup on a Raspberry Pi 5

Raspberry Pi OS Lite, 64-bit. `<pi>` is the SSH name of the Pi.

```bash
# on the Pi
git clone https://github.com/NoahRolli/skylla.git ~/skylla
~/skylla/scripts/setup-pi.sh

# on the computer where the arm was calibrated with LeRobot
ssh <pi> 'mkdir -p ~/.cache/huggingface/lerobot'
scp -r ~/.cache/huggingface/lerobot/calibration <pi>:.cache/huggingface/lerobot/
cd skylla/frontend && npm install && npm run build && scp -r dist <pi>:skylla/frontend/

# on the Pi
cd ~/skylla/backend && ../.venv/bin/python -m skylla.auth set
~/skylla/service/install-linux.sh
```

All settings are explained in [.env.example](.env.example). Without a password
Skylla listens on the Pi itself only.

On a Mac it runs in the Python environment of LeRobot: install
`backend/requirements.txt`, build the frontend, then `service/install.sh`.

## Testing the joints

Moves every joint a little and measures whether it follows. Clear the space
around the arm first.

```bash
scp scripts/joint_check.py <pi>:/tmp/ && ssh -t <pi> python3 /tmp/joint_check.py
```

## Roadmap

- [x] Hand, face and object following, search with feedback
- [x] Argos as a separate service
- [x] Own Raspberry Pi, login, access by VPN
- [x] Voice commands, also through Metis
- [x] Top camera, live pose in the 3D model of the flat
- [ ] Mount the ParaFlex gripper and the distance sensor
- [ ] Recognise objects in the top view and know where they lie
- [ ] Pick things up and hand them over
- [ ] Long term: turn over vinyl records

## License

MIT, see [LICENSE](LICENSE). Argos is a separate project under AGPL-3.0. Skylla
uses it over the network only and contains none of its code.
