# embodied-runtime

**Intelligence with somewhere to live.**

A Python runtime for embodied AI agents with persistent memory, autonomous
Jobs, sensing, action, and human oversight.

[Mira](agents/mira/charter.md) is our reference robot. She runs on a Raspberry Pi
Zero 2 W. When we asked her how she'd explain the project to a developer, she
put it this way.

> Embodiment gives an agent consequences to learn from; the runtime gives that activity structure and boundaries.
>
> — Mira, December 18, 2026

## What happens between conversations?

You can give Mira a recurring responsibility, like checking her surroundings.
If the camera returns a dark frame, she can record that visibility was poor,
explain what she couldn't assess, and leave a report for you to inspect later.
Whether that deserves an interruption depends on the instructions you gave her.

The same runtime supports an experiment that takes several sessions. In one
[TARSBox gait search](docs/simulation.md), all four new controllers fell on at
least one surface. Mira inspected the results, picked a controller that had
moved forward on both surfaces, and proposed reducing its leg swing while
holding the other settings fixed. She also pointed out that some of the
apparent progress could have come from the fall itself.

The operator authorized the simulation. The runtime recorded the plan and
results. Mira's proposed follow-up remained a proposal.

## Try a virtual body

With Python 3.13 or later, run these commands from the repository root in a
Bash shell. This example runs locally without a robot, model provider, or API key.

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python main.py --console --no-local-console
```

At the `mira>` prompt, inspect the runtime, change the virtual body's orientation,
and read it back.

```text
status
body orient 15 5
body
quit
```

Look for `yaw_deg: 15.0` and `pitch_deg: 5.0` in the body report. The
[`--no-local-console` flag](docs/console.md) keeps this terminal interactive
while disabling the separate console socket.

## Build your own agent

| Start with a question | Explore |
| --- | --- |
| How do I talk to my robot or ask what it sees? | [Quick start](docs/startup.md#quick-start) · [Mira configurations](docs/mira-profiles.md) |
| What should carry over to the next session? | [Persistent memory](docs/persistent-memory.md) · [Conversation history](docs/conversation-history.md) |
| How do I schedule work and review the results? | [Jobs](docs/jobs.md) · [Tested Job patterns](docs/tested-jobs.md) |
| How do I give another agent its own identity and instructions? | [Mira's example](agents/mira/) · [Agent deployment](docs/agent-deployment.md) |
| What decisions belong to the runtime? | [Design principles](docs/design-principles.md) · [Architecture](docs/architecture.md) |

AI features need a configured model provider and may incur charges. Voice
needs supported audio hardware. Live camera questions require a camera and a
vision service. A fresh checkout leaves Mira's example Jobs uninstalled.

[Browse the full documentation →](docs/README.md)
