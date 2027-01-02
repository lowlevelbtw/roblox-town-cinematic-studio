<div align="center">

<img src="assets/brand/hero.svg" alt="Roblox Town Cinematic Studio" width="100%">

# Roblox Town Cinematic Studio

**Plan the story. Direct the scenes. Build the video.**

An open-source Agent Skill for creating cinematic stories in Roblox, from the first story idea through editing and final review.

[![Version](https://img.shields.io/badge/version-0.2.0-blue)](CHANGELOG.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

Created and maintained by **RITVIK** · [Brand guide](assets/brand/brand-guide.md) · [Project provenance](PROVENANCE.md)

</div>

<p align="center">
  <img src="assets/showcase/1795071267440.jpg" alt="Nighttime Roblox town environment used as a cinematic scene example" width="100%">
</p>

## What is this?

Making a short Roblox story takes more than writing dialogue. You also need to know where the scene happens, what the characters do, where the camera goes and whether you can actually record it with your setup.

Roblox Town Cinematic Studio gives your AI assistant a structured production workflow for Roblox town, roleplay and animated stories. Use it to:

- Find and improve story ideas.
- Write scripts with clear hooks, conflict, and endings.
- Design characters, scenes, shots, and camera direction.
- Plan how each scene can actually be produced.
- Keep characters, locations, props, and voices consistent.
- Prepare captions, audio, edits, and video assembly.

It is a **director and production workflow**, not a Roblox recording app or a standalone video editor. What the assistant can execute depends on the tools, software, hardware, and permissions available in your setup.

## Quick start

1. Install the skill:

```bash
npx skills add lowlevelbtw/roblox-town-cinematic-studio --skill roblox-town-director
```

2. Open your AI assistant and ask it to use `roblox-town-director`.

3. Try this prompt:

```text
IDEA

Give me three original concepts for a 60-second
Roblox town video. Include the hook, conflict,
visual moments and ending. Recommend the strongest
idea and explain how I could produce it.
```

## Choose your mode

| Mode | Use it for |
| --- | --- |
| IDEA | Find a concept |
| SCRIPT | Write the story |
| SHOOT | Plan scenes and camera shots |
| POST | Edit and assemble footage |
| REVIEW / FULL | Review or coordinate the project |

## Learn more

- [Skill instructions](skills/roblox-town-director/SKILL.md)
- [Production workflow](skills/roblox-town-director/references/production-workflow.md)
- [Reel study and story direction](skills/roblox-town-director/references/reel-study-and-direction.md)
- [Setup for different AI assistants](integrations/agent-skills-cli.md)
- [Examples](examples/)

Install creative tools separately. The skill cannot guarantee unsupported production features; remote voice cloning is disabled.

[Contributing](CONTRIBUTING.md) · [MIT License](LICENSE).
